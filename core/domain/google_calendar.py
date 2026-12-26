"""Google Calendar provider used as the authoritative user calendar.

The OAuth token is intentionally separate from Gmail so Calendar can be
reauthorized without touching mail access. Client credentials may be shared.
"""
from __future__ import annotations

import hashlib
import os
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2 import service_account
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

SCOPES = ["https://www.googleapis.com/auth/calendar.events"]
ROME = ZoneInfo("Europe/Rome")

TOKEN_PATH = Path(os.getenv(
    "CORA_GOOGLE_CALENDAR_TOKEN_PATH",
    "/state/google-calendar/token.json",
)).expanduser()
CREDENTIALS_PATH = Path(os.getenv(
    "CORA_GOOGLE_CALENDAR_CREDENTIALS_PATH",
    os.getenv("CORA_GMAIL_CREDENTIALS_PATH", "/state/gmail/credentials.json"),
)).expanduser()


SERVICE_ACCOUNT_PATH = Path(os.environ["CORA_GOOGLE_CALENDAR_SERVICE_ACCOUNT_PATH"]).expanduser() if os.getenv("CORA_GOOGLE_CALENDAR_SERVICE_ACCOUNT_PATH", "").strip() else None


def calendar_id() -> str:
    value = os.getenv("CORA_GOOGLE_CALENDAR_ID", "").strip()
    if SERVICE_ACCOUNT_PATH and (not value or value == "primary"):
        raise GoogleCalendarNotConnected("Configura l'ID del calendario condiviso (non primary).")
    return value or "primary"


class GoogleCalendarNotConnected(RuntimeError):
    pass


def token_exists() -> bool:
    return bool(SERVICE_ACCOUNT_PATH) or TOKEN_PATH.is_file()


def connection_fingerprint() -> str:
    """Pin an approval to one OAuth account without persisting its token."""
    if SERVICE_ACCOUNT_PATH:
        return hashlib.sha256(('service-account:' + _service_identity() + ':' + calendar_id()).encode()).hexdigest()
    credentials = Credentials.from_authorized_user_file(str(TOKEN_PATH), SCOPES)
    if not credentials.refresh_token:
        raise GoogleCalendarNotConnected("Token Google senza refresh token: ricollega l'account.")
    identity = (str(credentials.client_id or "") + ":" + credentials.refresh_token).encode("utf-8")
    return hashlib.sha256(identity).hexdigest()


def save_credentials(credentials):
    """Replace credentials atomically, with private permissions."""
    TOKEN_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".calendar-token-", dir=TOKEN_PATH.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            stream.write(credentials.to_json())
        os.replace(name, TOKEN_PATH)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def _service_identity() -> str:
    import json
    if not SERVICE_ACCOUNT_PATH or not SERVICE_ACCOUNT_PATH.is_file():
        raise GoogleCalendarNotConnected("File Service Account non trovato nel container.")
    try:
        with SERVICE_ACCOUNT_PATH.open(encoding="utf-8") as stream:
            data = json.load(stream)
        if data.get("type") != "service_account" or not data.get("client_email"):
            raise ValueError("Invalid service account")
        return str(data["client_email"])
    except (OSError, ValueError) as error:
        raise GoogleCalendarNotConnected("File Service Account non valido.") from error


def _credentials():
    if SERVICE_ACCOUNT_PATH:
        calendar_id()
        _service_identity()
        try:
            return service_account.Credentials.from_service_account_file(str(SERVICE_ACCOUNT_PATH), scopes=SCOPES)
        except (OSError, ValueError) as error:
            raise GoogleCalendarNotConnected("Credenziali Service Account non valide.") from error
    if not TOKEN_PATH.is_file():
        raise GoogleCalendarNotConnected("Google Calendar non collegato.")
    creds = Credentials.from_authorized_user_file(str(TOKEN_PATH), SCOPES)
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        save_credentials(creds)
    if not creds.valid:
        raise GoogleCalendarNotConnected("Token Google Calendar non valido: ricollega l'account.")
    return creds


def service():
    return build("calendar", "v3", credentials=_credentials(), cache_discovery=False)


def status() -> dict:
    if not token_exists():
        return {
            "connected": False,
            "provider": "local",
            "credentialsAvailable": (SERVICE_ACCOUNT_PATH.is_file() if SERVICE_ACCOUNT_PATH else CREDENTIALS_PATH.is_file()),
        }
    try:
        result = service().events().list(
            calendarId=calendar_id(),
            timeMin=datetime.now(UTC).isoformat(),
            maxResults=1,
            singleEvents=True,
            orderBy="startTime",
        ).execute()
        return {
            "connected": True,
            "provider": "google",
            "credentialsAvailable": (SERVICE_ACCOUNT_PATH.is_file() if SERVICE_ACCOUNT_PATH else CREDENTIALS_PATH.is_file()),
            "reachable": True,
            "nextSyncTokenAvailable": bool(result.get("nextSyncToken")),
        }
    except (RefreshError, GoogleCalendarNotConnected) as error:
        retryable = bool(getattr(error, "retryable", False))
        return {
            "connected": True, "provider": "google", "reachable": False,
            "credentialsAvailable": (SERVICE_ACCOUNT_PATH.is_file() if SERVICE_ACCOUNT_PATH else CREDENTIALS_PATH.is_file()), "reauthorizationRequired": not retryable and not bool(SERVICE_ACCOUNT_PATH),
            "error": ("Google Calendar temporaneamente non disponibile. Riprova." if retryable else
                      "Credenziali Google Calendar non valide: verifica la configurazione sul server."),
        }
    except Exception:
        # Provider exceptions may contain OAuth secrets, URLs or local paths.
        # Keep the public status independent of their message and class.
        return {
            "connected": True,
            "provider": "google",
            "credentialsAvailable": (SERVICE_ACCOUNT_PATH.is_file() if SERVICE_ACCOUNT_PATH else CREDENTIALS_PATH.is_file()),
            "reachable": False,
            "error": "Google Calendar non disponibile. Verifica il collegamento e riprova.",
        }


def _event_times(event: dict) -> tuple[str, str, bool]:
    start = event.get("start") or {}
    end = event.get("end") or {}
    if start.get("date"):
        return (datetime.fromisoformat(start["date"]).replace(tzinfo=ROME).isoformat(),
                datetime.fromisoformat(end["date"]).replace(tzinfo=ROME).isoformat(), True)
    return start["dateTime"], end["dateTime"], False


def _reminder_minutes(event: dict) -> int | None:
    reminders = event.get("reminders") or {}
    for reminder in reminders.get("overrides") or []:
        if reminder.get("method") == "popup" and isinstance(reminder.get("minutes"), int):
            return reminder["minutes"]
    return 30 if reminders.get("useDefault") else None


def normalize(event: dict) -> dict:
    start, end, all_day = _event_times(event)
    created = event.get("created") or event.get("updated") or datetime.now(UTC).isoformat()
    updated = event.get("updated") or created
    # Google sequence may stay unchanged after an ordinary edit; its ETag is the revision.
    etag = event.get("etag")
    version = (int(hashlib.sha256(etag.encode("utf-8")).hexdigest()[:12], 16) + 1
               if isinstance(etag, str) and etag else max(1, int(event.get("sequence") or 0) + 1))
    return {
        "id": event["id"],
        "title": event.get("summary") or "(senza titolo)",
        "start": start,
        "end": end,
        "all_day": all_day,
        "notes": event.get("description") or "",
        "reminder_minutes": _reminder_minutes(event),
        "version": version,
        "etag": etag,
        "created_by": "Google Calendar",
        "updated_by": "Google Calendar",
        "created_at": created,
        "updated_at": updated,
        "deleted_at": None,
        "provider": "google",
        "html_link": event.get("htmlLink"),
    }


def _google_body(data: dict) -> dict:
    all_day = bool(data.get("all_day"))
    if all_day:
        start_dt = datetime.fromisoformat(str(data["start"]).replace("Z", "+00:00")).astimezone(ROME)
        end_dt = datetime.fromisoformat(str(data["end"]).replace("Z", "+00:00")).astimezone(ROME)
        start = {"date": start_dt.date().isoformat()}
        end = {"date": end_dt.date().isoformat()}
    else:
        start = {"dateTime": data["start"], "timeZone": "Europe/Rome"}
        end = {"dateTime": data["end"], "timeZone": "Europe/Rome"}
    reminder = data.get("reminder_minutes")
    reminders = (
        {"useDefault": False, "overrides": [{"method": "popup", "minutes": int(reminder)}]}
        if reminder is not None
        else {"useDefault": False, "overrides": []}
    )
    private = {"coraManaged": "true"}
    local_event_id = str(data.get("local_event_id") or "").strip()
    if local_event_id:
        private["coraLocalEventId"] = local_event_id
    return {
        "summary": str(data["title"]).strip(),
        "description": data.get("notes") or "",
        "start": start,
        "end": end,
        "reminders": reminders,
        "extendedProperties": {"private": private},
    }


def list_events(start: datetime, end: datetime) -> list[dict]:
    if (start.tzinfo is None or end.tzinfo is None or end <= start
            or end - start > timedelta(days=370)):
        raise ValueError("Intervallo non valido: indica il fuso e al massimo 370 giorni.")
    calendar_service = service()
    items: list[dict] = []
    page_token = None
    while True:
        params = dict(calendarId=calendar_id(),
                      timeMin=start.astimezone(UTC).isoformat(),
                      timeMax=end.astimezone(UTC).isoformat(),
                      singleEvents=True, orderBy="startTime", maxResults=2500)
        if page_token:
            params["pageToken"] = page_token
        result = calendar_service.events().list(**params).execute()
        items.extend(normalize(event) for event in result.get("items", [])
                     if event.get("status") != "cancelled")
        page_token = result.get("nextPageToken")
        if not page_token:
            return items


def get_event(event_id: str) -> dict:
    return normalize(service().events().get(calendarId=calendar_id(), eventId=event_id).execute())


def create_event(data: dict, *, request_id: str | None = None) -> dict:
    """Use caller's stable request ID to reconcile uncertain create responses."""
    calendar_service = service()
    body = _google_body(data)
    event_id = _local_google_id("manual:" + request_id) if request_id else None
    if event_id:
        body["id"] = event_id
    try:
        event = calendar_service.events().insert(
            calendarId=calendar_id(), body=body, sendUpdates="none",
        ).execute()
        normalized = normalize(event)
        from core.verification_usage import calendar_write
        calendar_write("create", normalized)
        return normalized
    except Exception:
        if not event_id:
            raise
        # Never retry the external write. A timed-out commit or 409 may
        # already have created this exact ID.
        try:
            existing = calendar_service.events().get(
                calendarId=calendar_id(), eventId=event_id
            ).execute()
        except Exception:
            raise  # Original request outcome stays unconfirmed to the caller.
        # Compare every user-controlled field. Missing all-day dates must not
        # make two different timed events appear equal (None == None).
        def boundary(value):
            if value.get("dateTime"):
                return ("timed", datetime.fromisoformat(value["dateTime"].replace("Z", "+00:00")))
            return ("day", value.get("date"))
        def reminder(value):
            return (bool(value.get("useDefault")), sorted(
                (item.get("method"), item.get("minutes")) for item in value.get("overrides", [])))
        if (existing.get("status") == "cancelled"
            or existing.get("summary") != body["summary"]
            or (existing.get("description") or "") != body["description"]
            or any(boundary(existing.get(key) or {}) != boundary(body[key]) for key in ("start", "end"))
            or reminder(existing.get("reminders") or {}) != reminder(body["reminders"])):
            raise ValueError("Chiave richiesta già usata per un evento diverso.") from None
        normalized = normalize(existing)
        from core.verification_usage import calendar_write
        calendar_write("create", normalized)
        return normalized


def _managed_local_event_ids(calendar_service=None) -> set[str]:
    calendar_service = calendar_service or service()
    identifiers: set[str] = set()
    page_token = None
    while True:
        params = {
            "calendarId": calendar_id(),
            "privateExtendedProperty": "coraManaged=true",
            "maxResults": 2500,
            "singleEvents": True,
            "showDeleted": False,
        }
        if page_token:
            params["pageToken"] = page_token
        result = calendar_service.events().list(**params).execute()
        for event in result.get("items", []):
            private = ((event.get("extendedProperties") or {}).get("private") or {})
            local_id = private.get("coraLocalEventId")
            if local_id:
                identifiers.add(str(local_id))
        page_token = result.get("nextPageToken")
        if not page_token:
            return identifiers


def _local_google_id(local_id: str) -> str:
    """Stable Google-compatible ID for an event originating in Cora.

    Google accepts base32hex (0-9, a-v), satisfied by SHA-256 hex digits.
    Deterministic IDs prevent duplicate inserts after timeouts or parallel sync.
    """
    return "cora" + hashlib.sha256(local_id.encode("utf-8")).hexdigest()[:40]


def _matches_local_identity(event: dict, local_id: str) -> bool:
    private = ((event.get("extendedProperties") or {}).get("private") or {})
    return private.get("coraLocalEventId") == local_id and private.get("coraManaged") == "true"


def publish_local_events(events: list[dict]) -> dict:
    """Export with stable event IDs: retries and parallel requests cannot duplicate.

    Previously, listing all managed events and then inserting with server-assigned
    IDs left a race between concurrent syncs and uncertain network responses.
    Existing legacy events are recognized by private local IDs; never remove them.
    """
    calendar_service = service()
    existing = _managed_local_event_ids(calendar_service)
    sent: list[dict] = []
    skipped: list[str] = []
    failed: list[dict] = []
    for local in events:
        local_id = str(local["id"])
        if local_id in existing:
            skipped.append(local_id)
            continue
        try:
            event_id = _local_google_id(local_id)
            payload = {**local, "local_event_id": local_id}
            body = {**_google_body(payload), "id": event_id}
            created = calendar_service.events().insert(
                calendarId=calendar_id(), body=body, sendUpdates="none",
            ).execute()
            sent.append({"localEventId": local_id,
                         "googleEventId": created.get("id") or event_id,
                         "title": local.get("title") or ""})
            existing.add(local_id)
            continue
        except Exception as error:
            # A 409 or a timeout after commit may mean our event exists already.
            # Read by the deterministic ID, not by title/date (which could refer
            # to unrelated appointments). Never perform a second insert here.
            try:
                remote = calendar_service.events().get(
                    calendarId=calendar_id(), eventId=event_id
                ).execute()
                if _matches_local_identity(remote, local_id):
                    existing.add(local_id)
                    skipped.append(local_id)
                    continue
            except Exception:
                pass
            failed.append({"localEventId": local_id, "title": local.get("title") or "",
                           "error": type(error).__name__})
    return {"sent": len(sent), "skipped": len(skipped),
            "failed": len(failed), "sentEvents": sent, "failedEvents": failed[:20]}

def _conditional_event_request(event_id: str, expected_version: int, *, data: dict | None = None) -> dict:
    """Reject stale revisions, then atomically enforce ETag using Google's If-Match."""
    from core.domain.calendar import CalendarConflict
    previous = get_event(event_id)
    if previous["version"] != expected_version:
        raise CalendarConflict("L'evento Google è cambiato: rileggilo prima di procedere.")
    etag = previous.get("etag")
    if not etag:
        raise CalendarConflict("Google non ha fornito una revisione verificabile: modifica rifiutata.")
    calendar_service = service()
    if data is None:
        request = calendar_service.events().delete(
            calendarId=calendar_id(), eventId=event_id, sendUpdates="none",
        )
    else:
        body = _google_body(data)
        if "reminder_minutes" not in data:
            # Preserve the provider's full reminder list, including calendar defaults.
            body.pop("reminders")
        request = calendar_service.events().patch(
            calendarId=calendar_id(), eventId=event_id, body=body, sendUpdates="none",
        )
    request.headers["If-Match"] = etag
    try:
        result = request.execute()
    except HttpError as error:
        if error.resp.status == 412:
            raise CalendarConflict("L'evento è cambiato su Google Calendar: aggiorna prima di approvare.") from error
        raise
    from core.verification_usage import calendar_write
    if data is not None:
        normalized = normalize(result)
        calendar_write("update", normalized)
        return normalized
    normalized = {**previous, "deleted_at": datetime.now(UTC).isoformat()}
    calendar_write("delete", normalized)
    return normalized


def update_event(event_id: str, data: dict, *, expected_version: int) -> dict:
    return _conditional_event_request(event_id, expected_version, data=data)


def delete_event(event_id: str, *, expected_version: int) -> dict:
    return _conditional_event_request(event_id, expected_version)


def verify_access() -> bool:
    service().events().list(
        calendarId=calendar_id(),
        timeMin=datetime.now(UTC).isoformat(),
        maxResults=1,
        singleEvents=True,
    ).execute()
    return True
