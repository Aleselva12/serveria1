"""Durable owner inbox and bounded per-subscription dispatch. No inference worker."""
from datetime import UTC, timedelta
from uuid import NAMESPACE_URL, uuid5


def schedule(run, node_id, title, deliver_at, *, target=None, inbox_only=False,
             kind="reminder", url="/#automations", key=None, lifetime=3600):
    from core.infra.database import db_connection

    identifier = uuid5(NAMESPACE_URL, key or f"cora:reminder:{run['draft_id']}:{node_id}:{deliver_at.isoformat()}")
    with db_connection() as conn:
        conn.execute("""INSERT INTO app_notifications
            (id, created_at, source, kind, severity, title, url, ref, push_target, push_state, push_until)
            VALUES (%s, %s, 'automation', %s, 'info', %s, %s, %s, %s, %s, %s)
            ON CONFLICT (id) DO NOTHING""", (identifier, deliver_at, kind, title, url, run["id"],
            target or None, "inbox" if inbox_only else "pending", deliver_at.astimezone(UTC) + timedelta(seconds=lifetime)))
    return str(identifier)


def _prepare(conn, now):
    conn.execute("""UPDATE app_notifications SET push_state='expired'
        WHERE source='automation' AND push_state IN ('pending','waiting','sending')
        AND COALESCE(push_until,created_at+interval '1 hour')<=%s""", (now,))
    # Freeze the recipient list on first dispatch. Never broaden a missing target.
    rows = conn.execute("""SELECT id,push_target FROM app_notifications
        WHERE source='automation' AND push_state IN ('pending','waiting')
        AND dismissed_at IS NULL AND created_at<=%s
        ORDER BY push_state,created_at DESC LIMIT 100 FOR UPDATE SKIP LOCKED""", (now,)).fetchall()
    for row in rows:
        count = conn.execute("""INSERT INTO automation_push_attempts(notification_id,device_id,retry_at)
            SELECT %s,id,%s FROM push_subscriptions WHERE active AND (%s::uuid IS NULL OR id=%s)
            ON CONFLICT DO NOTHING""", (row["id"], now, row["push_target"], row["push_target"])).rowcount
        conn.execute("UPDATE app_notifications SET push_state=%s WHERE id=%s",
                     ("sending" if count else "waiting", row["id"]))


def deliver_due(now):
    from core.domain import notifications
    from core.infra.database import db_connection

    now = now.astimezone(UTC)
    with db_connection() as conn:
        _prepare(conn, now)
    for _ in range(24):
        with db_connection() as conn:
            row = conn.execute("""SELECT a.notification_id,a.attempts,n.title,n.url,n.kind,
                COALESCE(n.push_until,n.created_at+interval '1 hour') AS deadline,
                s.id,s.endpoint,s.p256dh,s.auth,s.active
                FROM automation_push_attempts a JOIN app_notifications n ON n.id=a.notification_id
                JOIN push_subscriptions s ON s.id=a.device_id
                WHERE n.dismissed_at IS NULL AND n.push_state='sending'
                AND a.state IN ('pending','retry','sending') AND a.retry_at<=%s
                ORDER BY a.retry_at LIMIT 1 FOR UPDATE OF a SKIP LOCKED""", (now,)).fetchone()
            if not row:
                return
            pair = (row["notification_id"], row["id"])
            attempt = row["attempts"] + 1
            conn.execute("""UPDATE automation_push_attempts SET state='sending',attempts=%s,retry_at=%s
                WHERE notification_id=%s AND device_id=%s""", (attempt, now+timedelta(minutes=3), *pair))
        try:
            ok = row["active"] and attempt <= 4 and notifications.send_one(row, {
                "title": row["title"], "body": "Apri Cora per i dettagli",
                "url": row["url"], "tag": f"automation-{pair[0]}",
            }, ttl=max(1, int((row["deadline"]-now).total_seconds())))
        except Exception:
            ok = False
        state = "accepted" if ok else "failed" if attempt >= 4 or not row["active"] else "retry"
        with db_connection() as conn:
            conn.execute("SELECT id FROM app_notifications WHERE id=%s FOR UPDATE", (pair[0],))
            conn.execute("""UPDATE automation_push_attempts SET state=%s,retry_at=%s
                WHERE notification_id=%s AND device_id=%s AND attempts=%s""",
                (state, now+timedelta(seconds=30*2**min(attempt-1, 3)), *pair, attempt))
            conn.execute("""UPDATE app_notifications SET push_state=stats.outcome,
                pushed_at=CASE WHEN stats.outcome='accepted' THEN %s ELSE NULL END
                FROM (SELECT CASE WHEN bool_and(state='accepted') THEN 'accepted'
                    WHEN bool_or(state NOT IN ('accepted','failed')) THEN 'sending'
                    WHEN bool_or(state='accepted') THEN 'partial' ELSE 'failed' END AS outcome
                    FROM automation_push_attempts WHERE notification_id=%s) stats
                WHERE id=%s""", (now, pair[0], pair[0]))
