"""One local model execution at a time, bounded queue and cooperative cancellation."""
import contextvars
import os
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import uuid4

from core.generation_policy import run_timeout
from core.infra.event_bus import bus
from core.infra.execution_traces import append_event
from core.infra.run_states import TERMINAL, TRANSITIONS, DurabilityLost, EffectUncertain

current_run = contextvars.ContextVar("cora_run", default=None)

class RunStopped(BaseException):
    def __init__(self, reason='cancelled'):
        self.reason = reason
        super().__init__(reason)

@dataclass
class Run:
    thread_id: str
    id: str = field(default_factory=lambda: str(uuid4()))
    status: str = "queued"
    created: float = field(default_factory=time.monotonic)
    started: float | None = None
    finished: float | None = None
    cancel: threading.Event = field(default_factory=threading.Event)
    done: threading.Event = field(default_factory=threading.Event)
    reason: str = "cancelled"
    result: dict | None = None
    error_type: str | None = None
    approvals: list = field(default_factory=list)
    agents: dict = field(default_factory=dict)
    component_threads: set = field(default_factory=set)
    timings: dict = field(default_factory=dict)
    output: str = ""
    output_span: object = None
    thinking: str = ""
    display_spans: list = field(default_factory=list)
    thinking_span: str = ""
    thinking_truncated: bool = False
    timeout: float = field(default_factory=lambda: run_timeout())
    graph_version: str = "runtime-v1"
    durable: bool = False
    persistence_error: str | None = None
    lock: threading.RLock = field(default_factory=threading.RLock)

    def transition(self, status):
        with self.lock:
            if status not in TRANSITIONS.get(self.status, set()):
                raise ValueError(f"Invalid run transition {self.status} -> {status}")
            from core.operation_samples import boundary
            boundary(self, "run", status)
            if self.durable:
                from core.infra.run_lifecycle import transition_run
                try:
                    transition_run(self.id,status,expected_status=self.status,error_type=self.error_type,
                        result=self.result,approval_ids=self.approvals,
                        metadata={"graph_version":self.graph_version,"metrics":self.timings})
                except Exception as error:
                    self.persistence_error = type(error).__name__
                    raise DurabilityLost('RunStateNotPersisted') from error
            self.status = status
            if status == "running": self.started = time.monotonic()
            if status in TERMINAL: self.finished = time.monotonic()
            bus.publish("run.state", "runtime", run_id=self.id, thread_id=self.thread_id,
                        payload={"status": status})
            append_event(dict(run_id=self.id, thread_id=self.thread_id, graph_version=self.graph_version,
                timestamp=datetime.now(UTC).isoformat(), kind="run", status=status,
                span_id=None, parent_id=None, name="Cora runtime", metrics=dict(self.timings) if status in TERMINAL else {}, duration_ms=round((time.monotonic()-self.created)*1000,2), error_type=self.error_type))

    def stop(self, reason="cancelled"):
        with self.lock:
            if self.status in TERMINAL: return
            if self.cancel.is_set(): return
            if self.durable:
                from core.infra.run_lifecycle import mark_stop
                try: reason = mark_stop(self.id, reason)
                except Exception as error:
                    self.persistence_error = type(error).__name__
                    self.reason = 'interrupted'
                    self.cancel.set()
                    raise DurabilityLost('RunCancellationNotPersisted') from error
            self.reason = reason
            self.cancel.set()
            if self.status == "running": self.transition("cancelling")

    def check(self):
        if self.timeout > 0 and time.monotonic() - self.created >= self.timeout: self.stop("timed_out")
        if self.cancel.is_set(): raise RunStopped(self.reason)

    def snapshot(self):
        with self.lock:
            return {"id": self.id, "thread_id": self.thread_id, "status": self.status,
                "error_type": self.error_type, "result": self.result,
                "agents": dict(self.agents), "timings": dict(self.timings), "output": self.output,
                "thinking": self.thinking, "thinking_truncated": self.thinking_truncated,
                "approval_ids": list(self.approvals), "cancel_requested":self.cancel.is_set(),
                "stop_reason":self.reason if self.cancel.is_set() else None, "persistence_error":self.persistence_error,
                "elapsed_ms": round(((self.finished or time.monotonic())-self.created)*1000,2)}

class Runtime:
    def __init__(self, *, persistent=True):
        self.persistent = persistent
        self.runs = OrderedDict()
        self.lock = threading.RLock()
        self.slot = threading.Lock()
        self.closed = False
        self.last_foreground = time.monotonic()

    def submit(self, thread_id, execute, graph_version="runtime-v1", *, kind="chat", target="supervisor"):
        with self.lock:
            if self.closed: raise RuntimeError("Runtime in arresto.")
            active = [r for r in self.runs.values() if r.status not in TERMINAL]
            if len(active) >= int(os.getenv("CORA_RUN_QUEUE_SIZE", "8")):
                raise ValueError("Coda piena. Riprova più tardi.")
            if any(r.thread_id == thread_id for r in active):
                raise ValueError("Questa conversazione ha già un'esecuzione attiva.")
            self.last_foreground = time.monotonic()
            run = Run(thread_id, graph_version=graph_version)
            from core.models import performance_configuration
            run.timings["configuration"] = performance_configuration(target)
            try:
                import psutil
                memory = psutil.virtual_memory()
                run.timings["host"] = {
                    "logical_cpu_count": psutil.cpu_count() or 0,
                    "physical_cpu_count": psutil.cpu_count(logical=False) or 0,
                    "ram_total_gib": round(memory.total / 1024**3, 2),
                }
            except Exception:
                run.timings["host"] = {}
            run.durable = self.persistent
            if run.durable:
                from core.infra.run_lifecycle import create_run
                create_run(run_id=run.id, thread_id=thread_id, kind=kind, target=target, metadata={"graph_version":graph_version})
            self.runs[run.id] = run
            while len(self.runs) > 200:
                old = next((key for key, r in self.runs.items() if r.done.is_set()), None)
                if old is None: break
                del self.runs[old]
            bus.publish("run.state", "runtime", run_id=run.id, thread_id=thread_id, payload={"status": "queued"})
            append_event(dict(run_id=run.id,thread_id=thread_id,graph_version=run.graph_version,timestamp=datetime.now(UTC).isoformat(),kind="run",status="queued",name="Coda",duration_ms=0,span_id=None,parent_id=None,error_type=None))
            threading.Thread(target=self._work, args=(run, execute), daemon=True).start()
            threading.Thread(target=self._deadline, args=(run,), daemon=True).start()
            return run

    def _deadline(self, run):
        if run.timeout <= 0:
            return
        if not run.done.wait(run.timeout):
            try: run.stop("timed_out")
            except DurabilityLost: pass  # Worker stops at the next safe boundary; it keeps the slot until then.

    def _work(self, run, execute):
        acquired = False
        token = current_run.set(run)
        try:
            while not acquired:
                run.check()
                with self.lock:
                    first = next((r for r in self.runs.values() if r.status == "queued" and not r.cancel.is_set()), None)
                    if first is run:
                        acquired = self.slot.acquire(blocking=False)
                        if acquired: run.transition("running")
                if not acquired: run.cancel.wait(.1)
            run.check()
            run.timings["queue_ms"] = round((time.monotonic()-run.created)*1000,2)
            run.result = execute(run)
            run.check()
            run.transition("awaiting_approval" if run.approvals else "completed")
        except RunStopped:
            self._finish(run, run.reason)
        except Exception as error:
            run.error_type = type(error).__name__
            self._finish(run, "failed")
        except DurabilityLost:
            self._durability_failure(run)
        except EffectUncertain:
            run.error_type = 'EffectUncertain'
            self._finish(run, 'failed')
        finally:
            for actor in run.agents: run.agents[actor] = "idle"
            try:
                from core.infra.database import database_configured, db_connection
                if database_configured():
                    from psycopg.types.json import Jsonb
                    with db_connection() as conn:
                        conn.execute("UPDATE working_memory SET state=state || %s WHERE thread_id=ANY(%s)", (Jsonb({"status": run.status}), [run.thread_id, *run.component_threads]))
                    if run.durable and run.display_spans:
                        with db_connection() as conn:
                            conn.execute("""INSERT INTO visible_model_output(run_id,conversation_id,spans)
                                SELECT r.id,c.id,%s FROM runtime_runs r
                                LEFT JOIN conversations c ON c.id::text=r.thread_id
                                WHERE r.id=%s AND (r.kind<>'chat' OR c.id IS NOT NULL)
                                ON CONFLICT DO NOTHING""", (Jsonb(run.display_spans),run.id))
            except Exception as error:
                from core.infra.logging import report_swallowed_error
                report_swallowed_error("working_memory_status", error, component="runtime")
            if run.durable and run.status == "completed":
                try:
                    from core.domain.hybrid_memory import consolidate
                    consolidate(run.id)
                except Exception as error:
                    from core.infra.logging import report_swallowed_error
                    report_swallowed_error("hybrid_memory", error, component="runtime")
            with self.lock: self.last_foreground = time.monotonic()
            if acquired: self.slot.release()
            current_run.reset(token)
            run.done.set()

    def _finish(self, run, status):
        try:
            # stop() can be persisting 'cancelling' after setting the event.
            # Check and transition atomically with respect to that operation.
            with run.lock:
                if status in {'cancelled','timed_out'} and run.status == 'running': run.transition('cancelling')
                run.transition(status)
        except DurabilityLost: self._durability_failure(run)

    def _durability_failure(self, run):
        # Local emergency state is explicitly distinct from a committed terminal state.
        with run.lock:
            run.status = 'interrupted'
            run.finished = time.monotonic()
            run.error_type = 'DurabilityLost'
            run.persistence_error = run.persistence_error or 'OperationJournalUnavailable'
        with self.lock:
            self.closed = True
            for other in self.runs.values():
                if other is not run and other.status not in TERMINAL:
                    try: other.stop('interrupted')
                    except DurabilityLost: pass
        bus.publish('run.persistence_failed','runtime',run_id=run.id,thread_id=run.thread_id,
                    payload={'status':'interrupted','persisted':False})

    def get(self, identifier):
        with self.lock:
            return self.runs.get(identifier)

    def snapshot(self):
        with self.lock:
            return [r.snapshot() for r in self.runs.values() if r.status not in TERMINAL or r.persistence_error]

    def shutdown(self):
        # A terminal status can precede the worker's final database write.
        # Retain every unfinished run and wait without holding the runtime lock:
        # workers need it to release their slot and signal done.
        with self.lock:
            self.closed = True
            pending = [r for r in self.runs.values() if not r.done.is_set()]
        for r in pending:
            try: r.stop()
            except DurabilityLost: pass
        for r in pending:
            r.done.wait()

runtime = Runtime()


def publish_thinking(run, role, span, text):
    """Only output already shown to the owner. Never include it in chat history."""
    if not isinstance(text, str) or not text:
        return
    with run.lock:
        if span != run.thinking_span:
            run.thinking_span = span
            run.thinking = ""
            run.thinking_truncated = False
            bus.publish("thinking.reset", role, run_id=run.id, thread_id=run.thread_id)
        if not run.display_spans or span != run.display_spans[-1]["span"]:
            run.display_spans.append({"span": str(span), "role": role, "at": datetime.now(UTC).isoformat()})
            if len(run.display_spans) > 4:
                run.display_spans.pop(0)
                run.display_spans[0]["earlierOmitted"] = True
        run.timings.setdefault("first_thinking_ms", round((time.monotonic()-run.created)*1000, 2))
        run.timings["last_model_chunk_ms"] = round((time.monotonic()-run.created)*1000, 2)
        run.thinking_truncated = run.thinking_truncated or len(run.thinking) + len(text) > 24000
        run.thinking = (run.thinking + text)[-24000:]
        run.display_spans[-1].update(text=run.thinking, truncated=run.thinking_truncated)
        bus.publish("thinking.delta", role, run_id=run.id, thread_id=run.thread_id,
                    payload={"text": text[-24000:], "truncated": run.thinking_truncated})


def publish_text(run, role, span, text):
    """Root and explicitly streamed child graphs share one provisional output."""
    if not isinstance(text, str) or not text: return
    with run.lock:
        if span != run.output_span:
            run.output_span = span
            run.output = ""
            bus.publish("chat.reset", role, run_id=run.id, thread_id=run.thread_id)
        run.timings.setdefault("first_token_ms", round((time.monotonic()-run.created)*1000,2))
        run.output += text
        bus.publish("chat.delta", role, run_id=run.id, thread_id=run.thread_id, payload={"text":text})


def checkpoint():
    run = current_run.get()
    if run:
        from core.infra.run_lifecycle import cancel_requested
        from core.runtime_context import _deadline, _run_id
        child_id, child_deadline = _run_id.get(), _deadline.get()
        if cancel_requested(run.id) or (child_id and cancel_requested(child_id)): run.stop("cancelled")
        if child_deadline is not None and time.monotonic() >= child_deadline: run.stop("timed_out")
        run.check()
    else:
        from core.infra.run_lifecycle import cancel_requested
        from core.runtime_context import _deadline, _run_id
        if _run_id.get() and cancel_requested(_run_id.get()): raise RunStopped('cancelled')
        if _deadline.get() is not None and time.monotonic() >= _deadline.get(): raise RunStopped('timed_out')


def recover_interrupted():
    from core.infra.database import database_configured
    if database_configured():
        from core.infra.run_lifecycle import recover
        recover()

