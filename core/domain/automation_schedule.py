"""Scheduled starts of automation drafts.

A draft is scheduled by the configuration of its first start node::

    {"schedule": {"enabled": true, "time": "08:00", "days": [0, 1, 2, 3, 4], "mode": "dry_run"},
     "input": {"name": "value"}}

Days count from Monday = 0, the time is local (``CORA_TIMEZONE``, default Europe/Rome).
Each slot starts at most once: the slot is recorded before the run is queued, so a run
that cannot start is reported, not retried every tick. A slot missed by more than the
catch-up window (server off, restart) is skipped, never replayed later in the day.

The schedule queues an ordinary run in the same runner as manual runs, so the usual
rules hold: live write tools still ask for the owner's confirmation in Attività.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import uuid
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from core.domain import automation_drafts as drafts
from core.domain import automation_events as events
from core.domain import automation_runs as runs

TICK_SECONDS = 30
ALL_DAYS = [0, 1, 2, 3, 4, 5, 6]
TIME = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_LOCK = threading.RLock()
_STOP = threading.Event()
_THREAD = None
_DELIVERY = None
_INBOX = None


def timezone():
    try:
        return ZoneInfo(os.getenv("CORA_TIMEZONE", "Europe/Rome").strip() or "Europe/Rome")
    except (KeyError, ValueError):
        return ZoneInfo("Europe/Rome")


def schedule_problems(config):
    """Owner-facing problems of a start node's schedule; empty when absent or valid."""
    raw = (config or {}).get("schedule")
    if raw is None:
        return []
    if not isinstance(raw, dict):
        return ["la pianificazione non è valida."]
    problems = []
    if not isinstance(raw.get("time"), str) or not TIME.match(raw["time"]):
        problems.append("orario della pianificazione non valido (usa HH:MM).")
    minutes = raw.get("catchup", 10)
    if type(minutes) is not int or not 1 <= minutes <= 720:
        problems.append("recupero consentito da 1 a 720 minuti.")
    elif raw.get("event")=="mail.received" and minutes < 2:
        problems.append("per la posta in arrivo scegli almeno due minuti di recupero.")
    if raw.get("event") not in (None, "", "mail.ready", "mail.problem", *events.STREAMS):
        problems.append("evento non riconosciuto.")
    if raw.get("event") in events.CHAINS:
        try:
            uuid.UUID(str(raw.get("source")))
        except ValueError:
            problems.append("scegli il flusso di origine.")
    if raw.get("account","all") not in ("a","b","all"):
        problems.append("account non valido.")
    days = raw.get("days", ALL_DAYS)
    if not isinstance(days, list) or not days or any(isinstance(d, bool) or d not in ALL_DAYS for d in days):
        problems.append("giorni della pianificazione non validi.")
    if raw.get("mode", "dry_run") not in ("dry_run", "live"):
        problems.append("modalità della pianificazione non valida.")
    if not isinstance(raw.get("enabled", False), bool):
        problems.append("stato della pianificazione non valido.")
    inputs = (config or {}).get("input", {})
    if not isinstance(inputs, dict):
        problems.append("i valori di avvio devono essere un oggetto.")
    return problems


def schedule_of(draft):
    """The enabled, valid schedule of a draft with its start values, or None."""
    trigger = next((n for n in draft.get("nodes", []) if n.get("kind") == "trigger"), None)
    config = (trigger or {}).get("config") or {}
    raw = config.get("schedule")
    if not isinstance(raw, dict) or raw.get("enabled") is not True or schedule_problems(config):
        return None
    hour, minute = (int(part) for part in raw["time"].split(":"))
    if raw.get("event") in events.CHAINS and raw.get("source")==draft.get("id"):
        return None
    return {"account":raw.get("account","all"), "source":raw.get("source"), "event": raw.get("event"), "since": draft.get("updated_at"),
            "catchup": raw.get("catchup", 10), "hour": hour, "minute": minute, "days": sorted(set(raw.get("days", ALL_DAYS))),
            "mode": raw.get("mode", "dry_run"), "input": dict(config.get("input") or {})}


def due_slot(schedule, now):
    """Slot key ("YYYY-MM-DD HH:MM") if ``now`` (aware, local) is inside the start window."""
    if schedule.get("event") in events.STREAMS:
        return None
    if schedule.get("event"):
        from core.domain.mail_summary_jobs import morning
        item = morning()
        if not item:
            return None
        stamp = datetime.fromisoformat(item["finished_at"])
        success = item["status"] in ("ready", "empty")
        if success != (schedule["event"] == "mail.ready"):
            return None
        if schedule["since"] and stamp < datetime.fromisoformat(schedule["since"]):
            return None
        if stamp.astimezone(now.tzinfo).weekday() not in schedule["days"]:
            return None
        if 0 <= now.timestamp()-stamp.timestamp() < schedule["catchup"]*60:
            return schedule["event"] + ":" + item["day"]
        return None
    for offset in (0, -1):
        day = now + timedelta(days=offset)
        start = _wall_time(schedule, day)
        if day.weekday() in schedule["days"] and 0 <= now.timestamp()-start.timestamp() < schedule.get("catchup",10)*60:
            return day.strftime("%Y-%m-%d ") + f"{schedule['hour']:02d}:{schedule['minute']:02d}"
    return None


def _wall_time(schedule, day):
    # First occurrence in autumn. Shift a nonexistent spring hour by the DST gap.
    candidate = day.replace(hour=schedule["hour"], minute=schedule["minute"], second=0, microsecond=0, fold=0)
    return candidate.astimezone(UTC).astimezone(day.tzinfo)


def next_start(schedule, now):
    if schedule.get("event"):
        return None
    for offset in range(8):
        day = _wall_time(schedule, now + timedelta(days=offset))
        if day.weekday() in schedule["days"] and day.timestamp() > now.timestamp():
            return day
    return None


def _state_path(root=None):
    # Next to the runs folder, not inside it: every *.json there is read as a run record.
    return (root or runs.run_root()).parent / "automation_schedule.json"


def read_state(root=None):
    try:
        data = json.loads(_state_path(root).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_state(state, root=None):
    path = _state_path(root)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temp = tempfile.mkstemp(prefix=".schedule-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(state, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def _bindings():
    from core.tool_inventory import inventory
    return runs.bindings_from_inventory(inventory()["entries"])


def tick(now=None, *, bindings=None, create=None, draft_root=None, run_root=None):
    """Queue every scheduled draft whose slot is due. Returns {draft_id: outcome}."""
    now = now or datetime.now(timezone())
    create = create or runs.create_run
    outcomes = {}
    cache = {"windows":{}}

    def inventory():
        if bindings is not None:
            return bindings
        if "inventory" not in cache:
            cache["inventory"] = _bindings()
        return cache["inventory"]
    with _LOCK:
        state = read_state(run_root)
        active = runs.active_drafts(run_root)
        plans = []
        for draft in drafts.snapshots(draft_root):
            schedule = schedule_of(draft)
            plans.append((draft,schedule))
            if schedule and schedule["event"] in events.STREAMS:
                kind = schedule["event"]
                cache["windows"][kind] = max(cache["windows"].get(kind,0),schedule["catchup"])
        for draft,schedule in plans:
            if schedule and schedule["event"] in events.STREAMS:
                try:
                    result = events.dispatch(draft,schedule,now,cache,active,inventory,create,draft_root,run_root)
                except Exception as error:
                    result = {"outcome":"failed", "error":type(error).__name__}
                if not result and state.get(draft["id"],{}).get("outcome") == "waiting":
                    result = {"outcome":"expired", "error":"Finestra evento terminata o evento non più disponibile."}
                if result and state.get(draft["id"]) != result:
                    state[draft["id"]] = outcomes[draft["id"]] = result
                continue
            slot = schedule and due_slot(schedule, now)
            entry = state.get(draft["id"]) or {}
            # Reconcile a crash on either side of the atomic run write. A completed
            # or interrupted run is still evidence that the slot was consumed.
            reserved_id = None
            if entry.get("outcome") == "starting":
                reserved_id = entry.get("run_id")
                try:
                    existing = runs.get_run(reserved_id, run_root) if reserved_id else None
                except FileNotFoundError:
                    existing = None
                if existing and existing["draft_id"] == draft["id"] and existing["origin"] in ("schedule", "event"):
                    entry = {"slot": entry["slot"], "outcome": "queued", "run_id": reserved_id}
                elif (existing is not None or not reserved_id or entry["slot"] != slot
                      or entry.get("version") != draft["version"]):
                    # Older markers lack an ID. Retrying them could repeat live effects.
                    entry = {"slot": entry["slot"], "outcome": "failed",
                             "error": "Avvio interrotto. Verifica le esecuzioni prima di ripetere."}
                if entry["outcome"] != "starting":
                    state[draft["id"]] = outcomes[draft["id"]] = entry
                    reserved_id = None
            if not slot or (entry.get("slot") == slot and not reserved_id):
                continue
            slot_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"cora:slot:{draft['id']}:{slot}"))
            if runs.has_receipt(slot_id, run_root):
                # The state index may have disappeared after a successful enqueue.
                entry = {"slot": slot, "outcome": "queued", "run_id": slot_id}
            elif draft["id"] in active:
                entry = {"slot": slot, "outcome": "skipped", "error": "Un'esecuzione precedente non è ancora terminata."}
            else:
                # Record the slot first: a failure is reported once, never retried in a loop.
                reserved_id = reserved_id or slot_id
                state[draft["id"]] = {"slot": slot, "outcome": "starting",
                                      "run_id": reserved_id, "version": draft["version"]}
                _write_state(state, run_root)
                try:
                    run = create(draft["id"], draft["version"], schedule["mode"], schedule["input"],
                                 inventory(), root=run_root, draft_root=draft_root,
                                 origin="event" if schedule.get("event") else "schedule", reserved_id=reserved_id)
                    entry = {"slot": slot, "outcome": "queued", "run_id": run["id"]}
                except runs.RunRejected as error:
                    entry = {"slot": slot, "outcome": "rejected", "error": "; ".join(error.problems) or str(error)}
                except (OSError, ValueError, drafts.VersionConflict) as error:
                    entry = {"slot": slot, "outcome": "failed", "error": str(error)}
            state[draft["id"]] = entry
            outcomes[draft["id"]] = entry
        if outcomes:
            _write_state(state, run_root)
    return outcomes


def overview(now=None, draft_root=None, run_root=None):
    """Scheduled drafts with their next start and the outcome of the last slot."""
    now = now or datetime.now(timezone())
    state = read_state(run_root)
    rows = []
    for row in drafts.snapshots(draft_root):
        schedule = schedule_of(row)
        if not schedule:
            continue
        upcoming = next_start(schedule, now)
        rows.append({"draft_id": row["id"], "title": row["title"], "mode": schedule["mode"],
                     "event": schedule.get("event"), "time": f"{schedule['hour']:02d}:{schedule['minute']:02d}", "days": schedule["days"],
                     "next_start": upcoming.isoformat() if upcoming else None, "last": state.get(row["id"])})
    return rows


def _loop():
    from core.infra.logging import report_swallowed_error

    while not _STOP.is_set():
        try:
            if runs.runner_active():
                tick()
        except Exception as error:
            report_swallowed_error("automation_schedule_tick", error, component="automation_scheduler")
        _STOP.wait(TICK_SECONDS)


def _delivery_loop():
    from core.domain.automation_reminders import deliver_due
    from core.domain.mail_summary_jobs import queue_morning
    from core.infra.logging import report_swallowed_error

    while not _STOP.is_set():
        try:
            queue_morning(datetime.now(UTC))
        except Exception as error:
            report_swallowed_error("morning_delivery", error, component="automation_scheduler")
        try:
            deliver_due(datetime.now(UTC))
        except Exception as error:
            report_swallowed_error("automation_reminders_push", error, component="automation_scheduler")
        _STOP.wait(TICK_SECONDS)


def start():
    """Runs only in the process that owns the automation runner lock."""
    global _THREAD, _DELIVERY, _INBOX
    from core.domain.automation_inbox import monitor
    if _THREAD and _THREAD.is_alive() or not runs.runner_active():
        return
    _STOP.clear()
    _THREAD = threading.Thread(target=_loop, daemon=True, name="cora-automation-schedule")
    _THREAD.start()
    _DELIVERY = threading.Thread(target=_delivery_loop, daemon=True, name="cora-deliveries")
    _DELIVERY.start()
    _INBOX = threading.Thread(target=monitor,args=(_STOP,),daemon=True,name="cora-inbox-events")
    _INBOX.start()


def stop():
    _STOP.set()
    if _THREAD:
        _THREAD.join(timeout=2)
    if _DELIVERY:
        _DELIVERY.join(timeout=2)
    if _INBOX:
        _INBOX.join(timeout=2)
