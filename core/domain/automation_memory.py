"""Owner-only projections over frozen automation runs. No writes on execution or read."""
import hashlib
import json
from collections import Counter
from datetime import datetime
from uuid import UUID

from core.domain import automation_runs as runs
from core.domain.memory_library import CardCreate, MemoryConflict, _save_card
from core.infra.database import db_connection


def timeline(view, offset, limit):
    rows = []
    with db_connection() as conn:
        if view in ("all", "runtime"):
            for row in conn.execute(
                """SELECT id, target, status, created_at FROM runtime_runs
                   ORDER BY created_at DESC, id DESC LIMIT %s""", (offset + limit + 1,),
            ).fetchall():
                rows.append(dict(row, source="runtime", id=str(row["id"])))
        reviewed = set()
        if view != "runtime":
            reviewed = {(str(r["run_id"]), r["node_id"]) for r in conn.execute(
                "SELECT run_id, node_id FROM automation_memory_reviews").fetchall()}
    if view != "runtime":
        for row in runs.archive_rows():
            count = sum((row["id"], key) not in reviewed for key in row.get("proposals", []))
            if view == "pending" and not count:
                continue
            rows.append(dict(source="automation", id=row["id"], target=row["title"], status=row["status"],
                             created_at=datetime.fromisoformat(row["created_at"]), mode=row["mode"], pending=count))
    rows.sort(key=lambda r: (r["created_at"], r["id"], r["source"]), reverse=True)
    return {"items": rows[offset:offset+limit], "more": len(rows) > offset+limit}


def candidates(run):
    result = []
    for key in runs.summary(run).get("proposals", []):
        proposal = run["nodes"][key]["proposal"]
        data = json.dumps([run["id"], run["draft_version"], key, proposal], sort_keys=True)
        result.append(dict(proposal, node=key, fingerprint=hashlib.sha256(data.encode()).hexdigest()))
    return result


def evidence(run_id):
    run = runs.get_run(run_id)
    nodes = run["nodes"]
    ids = []
    for state in nodes.values():
        nid = state.get("notification_id")
        if state["kind"] == "reminder":
            nid = (state.get("result") or {}).get("notification_id")
        if nid:
            ids.append(UUID(nid))
    with db_connection() as conn:
        deliveries = conn.execute(
            """SELECT id, title, created_at, push_target, push_state, pushed_at, dismissed_at, ref,
                   (SELECT jsonb_agg(jsonb_build_object('label',s.label,'state',a.state,
                      'attempts',a.attempts) ORDER BY s.label,s.id)
                    FROM automation_push_attempts a JOIN push_subscriptions s ON s.id=a.device_id
                    WHERE a.notification_id=n.id) AS devices
               FROM app_notifications n WHERE source='automation' AND (ref=%s OR id=ANY(%s::uuid[]))
               ORDER BY created_at""", (run["id"], ids),
        ).fetchall()
        decisions = {r["node_id"]: r for r in conn.execute(
            """SELECT r.node_id, r.card_id, r.decided_at, r.fingerprint, v.document->>'state' AS state
               FROM automation_memory_reviews r LEFT JOIN memory_cards c ON c.id=r.card_id
               LEFT JOIN memory_card_versions v ON v.card_id=c.id AND v.version=c.current_version
               WHERE r.run_id=%s""", (UUID(run["id"]),),
        ).fetchall()}
    counts = Counter(n["status"] for n in nodes.values())
    outputs = [{"label": n["label"], "result": n.get("result")} for n in nodes.values()
               if n["kind"] == "output" and n["status"] == "done"]
    return {"literal": run, "deliveries": deliveries,
            "report": {"counts": counts, "outputs": outputs, "reason": run.get("error") or run.get("wait_reason"),
                       "delivery_states": Counter(d["push_state"] for d in deliveries),
                       "failed": [n["label"] for n in nodes.values() if n["status"] == "failed"]},
            "proposals": [dict(p, decision=decisions.get(p["node"])) for p in candidates(run)]}


def review(run_id, node, fingerprint, approve):
    run = runs.get_run(run_id)
    proposal = next((p for p in candidates(run) if p["node"] == node), None)
    if not proposal or proposal["fingerprint"] != fingerprint:
        raise MemoryConflict("Proposta assente o cambiata. Riapri la fonte.")
    uid = UUID(run["id"])
    with db_connection() as conn:
        inserted = conn.execute(
            """INSERT INTO automation_memory_reviews(run_id,node_id,fingerprint)
               VALUES (%s,%s,%s) ON CONFLICT DO NOTHING RETURNING run_id""",
            (uid, node, fingerprint),
        ).fetchone()
        if not inserted:
            raise MemoryConflict("Proposta già esaminata. Aggiorna il registro.")
        if not approve:
            return {"card_id": None}
        normalized = " ".join(proposal["content"].casefold().split())
        slug = "auto-" + hashlib.sha256(normalized.encode()).hexdigest()[:40]
        card = _save_card(conn, CardCreate(
            scope=proposal["scope"], slug=slug, title=proposal["title"], content=proposal["content"],
            description=f'Automazione «{run["title"]}» v{run["draft_version"]} · nodo {node}',
            state="approved", kind="note", assertion="inference", source_automation=uid,
        ), reviewed=True)
        conn.execute("UPDATE automation_memory_reviews SET card_id=%s WHERE run_id=%s AND node_id=%s",
                     (card["id"], uid, node))
        return {"card_id": card["id"]}
