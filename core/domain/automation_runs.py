"""Manual runs of automation drafts: queue, background runner and run records.

One run executes at a time in a background thread of the API process, so a slow tool
never blocks an HTTP request. A run that needs the owner's confirmation pauses without
holding the queue; when the request is resolved in Attività (which executes the tool
with its exact parameters) the run resumes from the next node.

After a restart, runs that were executing are marked interrupted and never replayed;
runs waiting for a confirmation keep waiting, since their state is on disk.
"""
from __future__ import annotations

import fcntl
import json
import os
import tempfile
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from core.domain import automation_drafts as drafts
from core.domain import automation_engine as engine

ACTIVE = {"queued", "running", "waiting_approval"}
FINAL = {"succeeded", "failed", "rejected", "cancelled", "interrupted"}
POLL_SECONDS = 15
_LOCK = threading.RLock()
_WAKE = threading.Event()
_STOP = threading.Event()
_CANCEL = set()
_THREAD = None
_RUNNER_LOCK = None


def run_root():
    # Default next to the drafts folder (/state/automation_drafts in Docker), so the
    # runs persist on the state volume without a compose.yml change, which the host
    # updater refuses to apply as an ordinary release.
    configured = os.getenv("CORA_AUTOMATION_RUNS_ROOT", "").strip()
    if configured:
        return Path(configured).expanduser().resolve()
    return drafts.draft_root().parent / "automation_runs"


def time_limit():
    """Seconds of active execution per run; time spent waiting for a confirmation is excluded."""
    try:
        return max(30, int(os.getenv("CORA_AUTOMATION_RUN_TIMEOUT_SECONDS", "1800")))
    except ValueError:
        return 1800


def _path(run_id, root=None):
    try:
        parsed = str(uuid.UUID(run_id))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("Identificativo dell’esecuzione non valido.") from None
    return (root or run_root()) / (parsed + ".json")


def _write(record, root=None):
    root = root or run_root()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temp = tempfile.mkstemp(prefix=".run-", dir=root)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(record, stream, ensure_ascii=False, allow_nan=False, default=str)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, _path(record["id"], root))
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def get_run(run_id, root=None):
    with _LOCK:
        return json.loads(_path(run_id, root).read_text(encoding="utf-8"))


SUMMARY_KEYS = ("id", "draft_id", "draft_version", "title", "mode", "status",
                "created_at", "started_at", "finished_at", "error", "origin", "priority", "recoveries", "chain", "event_type", "resource", "expires_at", "wait_reason")
# path -> ((mtime_ns, size), summary). The runner, the scheduler and the UI look at
# every run several times a minute: only files changed since the last look are
# parsed again (a year of daily runs took ~56 ms per full read on the server).
_INDEX: dict[str, tuple[tuple[int, int], dict]] = {}


def summary(run):
    row = {key: run.get(key) for key in SUMMARY_KEYS}
    if run.get("mode") == "live" and run.get("status") == "succeeded":
        row["proposals"] = [key for key, node in run.get("nodes", {}).items()
                            if node.get("proposal") and node["status"] == "done" and node["kind"] == "output"]
    return row


def archive_rows():
    with _LOCK:
        return [dict(row) for row in _summaries()]


def _summaries(root=None):
    """Summaries of every run, newest first. Read the full record with get_run()."""
    root = root or run_root()
    if not root.is_dir():
        return []
    rows, seen = [], set()
    for path in root.glob("*.json"):
        key = str(path)
        seen.add(key)
        try:
            info = path.stat()
            stamp = (info.st_mtime_ns, info.st_size)
            cached = _INDEX.get(key)
            if cached is None or cached[0] != stamp:
                cached = (stamp, summary(json.loads(path.read_text(encoding="utf-8"))))
                _INDEX[key] = cached
        except (OSError, ValueError):
            _INDEX.pop(key, None)
            continue
        rows.append(cached[1])
    prefix = str(root) + os.sep
    for key in [k for k in _INDEX if k.startswith(prefix) and k not in seen]:
        del _INDEX[key]
    return sorted(rows, key=lambda row: row["created_at"], reverse=True)


def has_receipt(ident, root):
    return _path(ident,root).exists()


def finished_since(start, root):
    with _LOCK:
        return [r for r in _summaries(root) if r["finished_at"] and datetime.fromisoformat(r["finished_at"]) >= start]


def active_drafts(root=None):
    with _LOCK:
        return {r["draft_id"] for r in _summaries(root) if r["status"] in ACTIVE}


def list_runs(draft_id, root=None, limit=50):
    with _LOCK:
        return [dict(run) for run in _summaries(root) if run["draft_id"] == draft_id][:limit]


def bindings_from_inventory(entries):
    """Inventory tool id -> the exact capability the runner calls, with its effect and schema."""
    result = {}
    for entry in entries:
        capabilities = entry.get("capabilities") or []
        if entry.get("kind") == "planned" or not capabilities:
            continue
        first = capabilities[0]
        result[entry["id"]] = {"capability": first["tool_id"], "contract_id": first["id"], "effect": first["effect"],
                               "input_schema": first.get("input_schema") or {}, "actor": first["actor"]}
    return result


class RunRejected(ValueError):
    """The run cannot start; ``problems`` lists the reasons for the owner."""

    def __init__(self, message, problems=()):
        super().__init__(message)
        self.problems = list(problems)


def create_run(draft_id, version, mode, run_input, bindings, root=None, draft_root=None, origin="manual", *, reserved_id=None, chain=None):
    """``origin`` is "manual" (the owner pressed start) or "schedule" (the draft's schedule)."""
    if mode not in {"dry_run", "live"}:
        raise ValueError("Modalità non valida.")
    if origin not in {"manual", "schedule", "event"}:
        raise ValueError("Origine dell’esecuzione non valida.")
    if not isinstance(run_input, dict) or len(json.dumps(run_input, ensure_ascii=False, default=str)) > 65536:
        raise ValueError("Valori di avvio non validi o troppo grandi.")
    draft = drafts.get_draft(draft_id, draft_root)
    if draft["version"] != version:
        raise drafts.VersionConflict("La bozza è cambiata. Ricaricala e salva prima di eseguire.")
    graph = {"nodes": draft["nodes"], "edges": draft["edges"]}
    used = {n.get("tool_id") for n in graph["nodes"] if n["kind"] == "tool"}
    snapshot = {key: value for key, value in bindings.items() if key in used}
    problems = engine.preflight(graph, snapshot)
    missing = [name for name in engine.input_names(graph) if name not in run_input]
    problems += [f"Manca il valore di avvio «{name}»." for name in missing]
    if problems:
        raise RunRejected("Il flusso non può essere eseguito.", problems)
    trigger = next((node["config"] for node in graph["nodes"] if node["kind"] == "trigger"), {})
    priority = trigger.get("priority", "normal")
    if priority not in ("low", "normal", "high"):
        raise RunRejected("Priorità non valida.")
    resource = trigger.get("resource", "any") if origin != "manual" else "any"
    if resource not in ("any","idle","gpu","light"):
        raise RunRejected("Requisito risorse non valido.")
    wait = trigger.get("waitMinutes", 30)
    if type(wait) is not int or not 1 <= wait <= 720:
        raise RunRejected("Attesa consentita da 1 a 720 minuti.")
    record = {"chain": chain or [draft_id], "resource":resource,
              "expires_at":(datetime.now(UTC)+timedelta(minutes=wait)).isoformat() if resource!="any" else None,
              "event_type": (trigger.get("schedule") or {}).get("event") if origin=="event" else None,
              "priority": priority, "id": reserved_id or str(uuid.uuid4()), "draft_id": draft_id, "draft_version": version, "title": draft["title"],
              "mode": mode, "origin": origin, "status": "queued", "input": run_input, "created_at": engine.now(), "started_at": None,
              "finished_at": None, "error": None, "active_seconds": 0.0,
              # Graph and tool bindings are frozen at start: a resumed run executes what the owner launched.
              "graph": graph, "bindings": snapshot, "nodes": engine.new_run_nodes(graph)}
    with _LOCK:
        if reserved_id and _path(reserved_id, root).exists():
            raise ValueError("Identificativo già utilizzato.")
        _write(record, root)
    _WAKE.set()
    return record


def withdraw_approval(approval_id):
    """Reject a cancelled run's pending confirmation, exactly like the owner's "Rifiuta".

    Nothing is executed. A request already approved, rejected or expired raises and stays as it is.
    """
    if approval_id.startswith("calendar:"):
        from core.domain.calendar import resolve_proposal
        resolve_proposal(approval_id[9:], False)
    else:
        from core.governance import resolve
        resolve(approval_id, False, "automazione annullata")


def cancel_run(run_id, root=None, withdraw=withdraw_approval):
    with _LOCK:
        run = get_run(run_id, root)
        if run["status"] not in ACTIVE:
            raise drafts.VersionConflict("L’esecuzione è già terminata.")
        if run["status"] == "running":
            run["cancel_requested"] = True
            _write(run, root)
            _CANCEL.add(run_id)  # stops before the next node; a tool already running finishes
            return run
        if run["status"] == "waiting_approval":
            run["cancel_requested"] = True
            _write(run, root)  # a restart must retry withdrawal, never resume the graph
        for state in run["nodes"].values():
            if state["status"] == "waiting_approval":
                # Before: the request stayed in Attività and could still be approved there.
                try:
                    if not state.get("approval_id"):
                        raise LookupError("missing approval id")
                    withdraw(state["approval_id"])
                    note = "Richiesta in Attività ritirata con l’annullamento."
                except (ValueError, LookupError):
                    note = "Richiesta in Attività non ritirata (già gestita, scaduta o assente): controllala in Attività."
                except Exception:
                    run["error"] = "Annullamento in corso. Ritiro della richiesta in Attività da riprovare."
                    _write(run, root)
                    return run
                state.update(status="cancelled", note=note)
        run.pop("cancel_requested", None)
        run.update(status="cancelled", finished_at=engine.now(), error="Esecuzione annullata dall’utente.")
        _write(run, root)
        return run


def approval_decision(approval_id):
    """Current state of a confirmation request, from the action or calendar approval store."""
    from core.infra.database import db_connection
    if approval_id.startswith("calendar:"):
        with db_connection() as conn:
            row = conn.execute("SELECT status FROM calendar_proposals WHERE id=%s", (uuid.UUID(approval_id[9:]),)).fetchone()
        if not row:
            return {"status": "failed", "error_type": "ProposalMissing"}
        return {"status": row["status"], "result": {"proposal_id": approval_id[9:], "status": row["status"]}}
    with db_connection() as conn:
        row = conn.execute("SELECT status, result, error_type, expires_at < NOW() AS expired FROM action_approvals WHERE id=%s",
                           (uuid.UUID(approval_id),)).fetchone()
    if not row:
        return {"status": "failed", "error_type": "ApprovalMissing"}
    if row["status"] == "pending":
        return {"status": "expired" if row["expired"] else "pending"}
    return {"status": row["status"], "result": row["result"], "error_type": row["error_type"]}


def _execute(capability, payload):
    from core.governance import execute_capability
    return execute_capability(capability, payload)


def process(run, root=None, execute=_execute, decide=approval_decision):
    """Advance one run as far as possible. Returns the updated record."""
    with _LOCK:
        fresh = get_run(run["id"], root)
    if fresh["status"] != run["status"]:
        return fresh  # cancelled while it was waiting in the queue
    run = fresh
    if run.get("cancel_requested"):
        return cancel_run(run["id"], root)
    if run["status"] == "waiting_approval":
        waiting = [(node_id, state) for node_id, state in run["nodes"].items() if state["status"] == "waiting_approval"]
        for node_id, state in waiting:
            decision = decide(state["approval_id"])
            if decision["status"] == "pending":
                return get_run(run["id"], root)
            engine.apply_approval(run, node_id, decision)
    if run["status"] == "queued":
        run["started_at"] = engine.now()
    started = time.monotonic()
    budget = time_limit() - run.get("active_seconds", 0.0)

    def should_stop():
        if run["id"] in _CANCEL:
            return True
        if time.monotonic() - started > budget:
            run["timed_out"] = True
            return True
        return False

    def persist(current):
        with _LOCK:
            if current["id"] in _CANCEL and current["status"] == "running":
                current["cancel_requested"] = True
            _write(current, root)

    with _LOCK:
        # A concurrent cancellation may have completed while decide() was reading the database.
        latest = get_run(run["id"], root)
        if latest["status"] != run["status"] or latest.get("cancel_requested"):
            return latest
        run["status"] = "running"
        _write(run, root)
    try:
        engine.advance(run, run["graph"], run["bindings"], execute, should_stop=should_stop, persist=persist)
    except Exception as error:  # a defect in the engine must not leave the run "running"
        run.update(status="failed", error="Errore interno dell’esecutore (" + type(error).__name__ + ").")
    if run.pop("timed_out", False) and run["status"] == "cancelled":
        run["status"], run["error"] = "failed", "Tempo massimo di esecuzione superato."
    run["active_seconds"] = round(run.get("active_seconds", 0.0) + time.monotonic() - started, 1)
    if run["status"] in FINAL:
        run["finished_at"] = engine.now()
    with _LOCK:
        # An in-flight tool may return a new approval after the owner pressed Cancel.
        withdraw = run["id"] in _CANCEL and run["status"] == "waiting_approval"
        run.pop("cancel_requested", None)
        if withdraw:
            run["cancel_requested"] = True
        _write(run, root)
        _CANCEL.discard(run["id"])
        return cancel_run(run["id"], root) if withdraw else run


def _wait_reason(resource):
    if resource == "idle":
        from core.runtime import runtime
        if runtime.slot.locked() or time.monotonic()-runtime.last_foreground < 120:
            return "Attendo due minuti di inattività del runtime."
        return None
    from core.server_samples import latest
    sample = latest()
    if not sample:
        return "Misure del server assenti o scadute."
    if sample.get("ramPercent",100) >= 85:
        return "RAM occupata almeno all’85%."
    if resource == "light":
        return "CPU occupata almeno al 70%." if sample.get("cpuPercent",100) >= 70 else None
    if not any((d.get("freeMiB") or 0) >= 4096 and isinstance(d.get("percent"),(int,float))
               and d["percent"] < 15 for d in sample.get("devices",[])):
        return "Attendo una GPU sotto il 15% con almeno 4 GiB liberi."
    return None


def _next_queued(root=None):
    with _LOCK:
        queued = sorted((r for r in _summaries(root) if r["status"] == "queued"),
                        key=lambda r: ({"high":0,"normal":1,"low":2}.get(r.get("priority"),1), r["created_at"]))
        for row in queued:
            if row.get("resource") in (None,"any"):
                return dict(row)
            now = datetime.now(UTC)
            if now >= datetime.fromisoformat(row["expires_at"]):
                record = get_run(row["id"],root)
                record.update(status="failed",finished_at=now.isoformat(),
                              error="Attesa massima in coda superata. " + (row.get("wait_reason") or ""))
                _write(record,root)
                continue
            reason = _wait_reason(row["resource"])
            if row.get("wait_reason") != reason:
                record = get_run(row["id"],root)
                record["wait_reason"] = reason
                _write(record,root)
            if reason is None:
                return dict(row)
    return None


def _loop():
    last_poll = 0.0
    while not _STOP.is_set():
        try:
            run = _next_queued()
            if run:
                process(run)
                continue
            if time.monotonic() - last_poll >= POLL_SECONDS:
                last_poll = time.monotonic()
                with _LOCK:
                    waiting_runs = [dict(r) for r in _summaries() if r["status"] == "waiting_approval"]
                for waiting in waiting_runs:
                    try:
                        process(waiting)
                    except Exception as error:
                        # Database unavailable: retry at the next poll, but leave a trace.
                        from core.infra.logging import report_swallowed_error
                        report_swallowed_error("automation_approval_poll", error, component="automation_runner")
                        continue
        except Exception as error:
            # Keep the runner alive; a failure here must not silently stop automations.
            from core.infra.logging import report_swallowed_error
            report_swallowed_error("automation_runner_cycle", error, component="automation_runner")
        _WAKE.wait(POLL_SECONDS)
        _WAKE.clear()


def recover_interrupted(root=None):
    with _LOCK:
        for row in _summaries(root):
            if row["status"] != "running":
                continue
            run = get_run(row["id"], root)
            if run.get("cancel_requested"):
                # The last checkpoint may already contain the late approval.
                _CANCEL.discard(run["id"])
                if any(s["status"] == "waiting_approval" for s in run["nodes"].values()):
                    run["status"] = "waiting_approval"
                    _write(run, root)
                    cancel_run(run["id"], root)
                else:
                    # No receipt to withdraw. Do not claim that an in-flight effect was undone.
                    run.pop("cancel_requested")
                    run.update(status="interrupted", finished_at=engine.now(),
                               error="Riavvio durante l’annullamento. Verifica l’esito in Attività.")
                    _write(run, root)
                continue
            # Resume only replay-safe runs, once. Never rerun an uncertain live tool call.
            if (not run.get("recoveries") and (run["mode"] == "dry_run" or not run["bindings"])
                    and any(n["kind"] == "trigger" and n["config"].get("recover") is True
                            for n in run["graph"]["nodes"])):
                run.update(status="queued", recoveries=1)
                _write(run, root)
                continue
            for state in run["nodes"].values():
                if state["status"] == "running" or (state["status"] == "pending" and state.get("started_at")):
                    state.update(status="failed", error="interrotto dal riavvio: controlla in Attività l’esito prima di ripetere.")
            run.update(status="interrupted", finished_at=engine.now(),
                       error="Esecuzione interrotta dal riavvio del server. Non viene ripresa automaticamente.")
            _write(run, root)


def runner_active():
    return _RUNNER_LOCK is not None


def _acquire_runner_lock():
    """Only one process per state directory runs automations (see mail_summary_jobs)."""
    global _RUNNER_LOCK
    try:
        run_root().mkdir(parents=True, exist_ok=True, mode=0o700)
        handle = open(run_root() / "runner.lock", "a+")
    except OSError:
        return False
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return False
    _RUNNER_LOCK = handle
    return True


def start():
    global _THREAD
    if _THREAD and _THREAD.is_alive():
        return
    if _RUNNER_LOCK is None and not _acquire_runner_lock():
        return
    try:
        recover_interrupted()
    except OSError:
        pass
    _STOP.clear()
    _THREAD = threading.Thread(target=_loop, daemon=True, name="cora-automation-runs")
    _THREAD.start()


def stop():
    global _RUNNER_LOCK
    _STOP.set()
    _WAKE.set()
    if _THREAD:
        _THREAD.join(timeout=2)
    if _RUNNER_LOCK is not None:
        try:
            fcntl.flock(_RUNNER_LOCK, fcntl.LOCK_UN)
        finally:
            _RUNNER_LOCK.close()
            _RUNNER_LOCK = None
