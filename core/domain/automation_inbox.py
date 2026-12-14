"""Only poll authorized accounts referenced by enabled mail.received rules."""
from datetime import UTC, datetime, timedelta

from core.domain import automation_drafts as drafts
from core.domain import automation_events as events

# Only public status. No account addresses, message IDs or provider responses.
_health = {}


def health():
    return dict(_health)


def subscriptions(now):
    from core.domain.automation_schedule import schedule_of

    requested = {}
    for item in drafts.list_drafts():
        rule = schedule_of(drafts.get_draft(item["id"]))
        if not rule or rule["event"] != "mail.received":
            continue
        since = max(datetime.fromisoformat(rule["since"]), now-timedelta(minutes=rule["catchup"]))
        for key in ("a","b") if rule["account"]=="all" else (rule["account"],):
            requested[key] = min(requested.get(key,since),since)
    return requested


def collect(api, since, known):
    """Bound each pass. Do not fetch bodies, headers or senders."""
    token = None
    pending = []
    for _ in range(5):
        page = api.list(userId="me", q=f"in:inbox after:{int(since.timestamp())-1}",
                        maxResults=100, pageToken=token, fields="messages/id,nextPageToken").execute()
        for item in page.get("messages",[]):
            key = item["id"]
            if key in known:
                continue
            detail = api.get(userId="me",id=key,format="metadata",fields="internalDate").execute()
            at = datetime.fromtimestamp(int(detail["internalDate"])/1000,UTC)
            if at >= since:
                pending.append((key,at))
            if len(pending) >= 50:
                return pending
        token = page.get("nextPageToken")
        if not token:
            break
    return pending


def check(account, since):
    from core.domain import mail
    from core.infra.database import db_connection

    if not mail.token_path(account).is_file():
        raise ValueError("Account non collegato")
    with db_connection() as conn:
        known = {row["event_id"].split(":",1)[1] for row in conn.execute(
            """SELECT event_id FROM automation_events WHERE event_type='mail.received'
               AND occurred_at >= %s AND details->>'account'=%s""",(since,account)).fetchall()}
    api = mail.service(account).users().messages()
    pending = collect(api,since,known)
    if pending:
        with db_connection() as conn:
            for key, at in pending:
                events.publish(conn,"mail.received",account+":"+key,at,{"account":account,"message_id":key})


def monitor(stop):
    from core.infra.database import db_connection
    from core.infra.logging import report_swallowed_error

    cleanup_at = datetime.min.replace(tzinfo=UTC)
    while not stop.is_set():
        try:
            requested = subscriptions(datetime.now(UTC))
            for disabled in set(_health) - set(requested):
                _health.pop(disabled,None)
            for account,since in requested.items():
                try:
                    check(account,since)
                    _health[account] = {"at":datetime.now(UTC).isoformat(),"ok":True}
                except Exception as error:
                    _health[account] = {"at":datetime.now(UTC).isoformat(),"ok":False}
                    report_swallowed_error("mail_watch_"+account,error,component="automation_events")
        except Exception as error:
            report_swallowed_error("mail_watch",error,component="automation_events")
        if datetime.now(UTC) >= cleanup_at:
            try:
                with db_connection() as conn:
                    conn.execute("DELETE FROM automation_events WHERE occurred_at < now() - interval '24 hours'")
                cleanup_at = datetime.now(UTC)+timedelta(hours=1)
            except Exception as error:
                report_swallowed_error("event_cleanup",error,component="automation_events")
        stop.wait(60)
