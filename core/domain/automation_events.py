"""Event projections over committed sources. No generic command or public publish endpoint."""
from datetime import UTC, datetime, timedelta
from uuid import NAMESPACE_URL, uuid4, uuid5

from core.domain import automation_runs as runs

CHAINS = ("flow.succeeded", "flow.failed")
STREAMS = (*CHAINS, "mail.received", "library.added", "attachment.added", "audio.added",
           "audio.completed", "chat.completed", "chat.failed", "server.alert", "gpu.available",
           "ollama.down", "ollama.up")
MAX_DEPTH = 5


def publish(connection, kind, key, at, details):
    from psycopg.types.json import Jsonb
    connection.execute("""INSERT INTO automation_events(event_type,event_id,occurred_at,details)
        VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING""", (kind, key, at, Jsonb(details)))


def library_added(relative_path):
    """The file is already published. A diagnostic failure cannot undo the copy."""
    try:
        from core.infra.database import database_configured, db_connection
        if database_configured():
            with db_connection() as conn:
                publish(conn, "library.added", str(uuid4()), datetime.now(UTC), {"path": relative_path})
    except Exception as error:
        from core.infra.logging import report_swallowed_error
        report_swallowed_error("library_event", error, component="automation_events")


def _runtime_rows(conn, kind, start, now):
    category = kind.split(".")[0]
    statuses = ["completed"] if kind.endswith(".completed") else ["failed", "timed_out", "interrupted"]
    return conn.execute("""SELECT e.aggregate_id AS id,e.timestamp AS at,
            jsonb_build_object('status',e.event->'payload'->>'status',
                'record_id',CASE WHEN r.kind='audio' THEN split_part(r.thread_id,':',2) ELSE r.thread_id END) AS details
        FROM domain_events e JOIN runtime_runs r ON r.id=e.aggregate_id
        WHERE e.type='run.committed' AND e.timestamp BETWEEN %s AND %s
        AND e.component_run_id=e.root_run_id AND r.kind=%s
        AND (r.kind<>'chat' OR EXISTS (SELECT 1 FROM conversations c WHERE c.id::text=r.thread_id))
        AND e.event->'payload'->>'status'=ANY(%s) ORDER BY e.sequence""",
        (start, now, category, statuses)).fetchall()


def _changes(rows, kind):
    """Require a known opposite state followed by two consecutive confirmations."""
    previous = None
    last_at = None
    count = 0
    events = []
    for row in rows:
        at, data = row["at"], row["data"]
        if last_at and (at-last_at).total_seconds() > 45:
            previous, count = None, 0
        last_at = at
        if kind == "gpu.available":
            cards = data.get("devices") or []
            usable = [d for d in cards if isinstance(d.get("percent"), (float,int))
                      and isinstance(d.get("freeMiB"), (float,int))]
            if not usable:
                previous, count = None, 0
                continue
            match = any(d["percent"] < 15 and d["freeMiB"] >= 4096 for d in usable)
        else:
            if type(data.get("ollama")) is not bool:
                previous, count = None, 0
                continue
            match = data["ollama"] == (kind == "ollama.up")
        if not match:
            previous, count = False, 0
        elif previous is False:
            count += 1
            if count == 2:
                events.append({"id":at.isoformat(), "at":at})
                previous = True
    return events


def rows_for(kind, start, now, root):
    if kind in CHAINS:
        states = {"succeeded"} if kind=="flow.succeeded" else {"failed", "interrupted", "rejected"}
        return [{"id":r["id"], "at":datetime.fromisoformat(r["finished_at"]), "source":r["draft_id"],
                 "chain":r.get("chain") or [r["draft_id"]], "details":{"status":r["status"]}}
                for r in runs.finished_since(start,root) if r["mode"]=="live" and r["status"] in states]
    from core.infra.database import db_connection
    with db_connection() as conn:
        conn.execute("SET LOCAL statement_timeout = '2s'")
        if kind in ("mail.received", "library.added"):
            return conn.execute("""SELECT event_id AS id,occurred_at AS at,details FROM automation_events
                WHERE event_type=%s AND occurred_at BETWEEN %s AND %s""",(kind,start,now)).fetchall()
        if kind in ("gpu.available","ollama.up","ollama.down"):
            rows = conn.execute("""SELECT sampled_at AS at,
                jsonb_build_object('devices',data->'devices','ollama',data->'ollama') AS data FROM server_samples
                WHERE sampled_at BETWEEN %s AND %s ORDER BY sampled_at""",(start-timedelta(seconds=100),now)).fetchall()
            return _changes(rows,kind)
        if kind == "server.alert":
            return conn.execute("""SELECT id,created_at AS at FROM app_notifications
                WHERE source='health' AND severity IN ('warning','error') AND created_at BETWEEN %s AND %s""",
                (start,now)).fetchall()
        if kind == "attachment.added":
            return conn.execute("""SELECT id,created_at AS at FROM chat_attachments
                WHERE created_at BETWEEN %s AND %s""",(start,now)).fetchall()
        if kind == "audio.added":
            return conn.execute("""SELECT id,created_at AS at FROM audio_records
                WHERE NOT archived AND created_at BETWEEN %s AND %s""",(start,now)).fetchall()
        return _runtime_rows(conn,kind,start,now)


def dispatch(draft, rule, now, cache, active, bindings, create, draft_root, run_root):
    """One pending event per flow per tick. The canonical run file is the receipt."""
    kind, ident = rule["event"], draft["id"]
    since = max(datetime.fromisoformat(draft["updated_at"]).timestamp(), now.timestamp()-rule["catchup"]*60)
    if kind not in cache:
        start = datetime.fromtimestamp(now.timestamp()-cache["windows"][kind]*60, UTC)
        cache[kind] = sorted(rows_for(kind,start,now,run_root),key=lambda r:(r["at"],str(r["id"])))
    for row in cache[kind]:
        stamp, key = row["at"], str(row["id"])
        if not since < stamp.timestamp() <= now.timestamp() or stamp.astimezone(now.tzinfo).weekday() not in rule["days"]:
            continue
        if kind in CHAINS and row["source"] != rule["source"]:
            continue
        details = row.get("details") or {}
        if kind=="mail.received" and rule["account"] not in ("all",details.get("account")):
            continue
        chain = row.get("chain", [])
        if ident in chain or len(chain) >= MAX_DEPTH:
            continue
        slot = kind+":"+key
        rid = str(uuid5(NAMESPACE_URL, f"cora:event:{ident}:{slot}"))
        if runs.has_receipt(rid,run_root):
            continue
        if ident in active:
            return dict(slot=slot,outcome="waiting", reason="Flusso già in esecuzione")
        event = {**details,"id":key,"type":kind,"at":stamp.isoformat()}
        try:
            run = create(ident,draft["version"],rule["mode"],{**rule["input"],"event":event},bindings(),
                         root=run_root,draft_root=draft_root,origin="event",reserved_id=rid,
                         chain=[*chain,ident])
        except runs.RunRejected as error:
            return dict(slot=slot,outcome="rejected",error="; ".join(error.problems) or str(error))
        return dict(slot=slot,outcome="queued",run_id=run["id"])
    return None
