"""Owner-only projections. Never feed visible model output into recall."""
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from core import server_samples
from core.access import owner_dependency
from core.infra.database import db_connection
from core.infra.observability import read
from core.infra.run_lifecycle import get_run

router = APIRouter(prefix="/memory/server", dependencies=[Depends(owner_dependency("runtime"))])


@router.get("")
def server_history(before: datetime | None = None):
    with db_connection() as conn:
        samples = conn.execute("""SELECT data FROM server_samples WHERE sampled_at<=COALESCE(%s,now())
            ORDER BY sampled_at DESC LIMIT 60""", (before,)).fetchall()
    return {"live": server_samples.latest() if before is None else None, "history": [r["data"] for r in samples]}


@router.get("/{run_id}")
def server_run(run_id: UUID):
    from core.operation_samples import evidence
    from core.runtime import runtime

    try:
        run = get_run(str(run_id))
    except KeyError:
        raise HTTPException(404, "Esecuzione non trovata") from None
    with db_connection() as conn:
        samples = conn.execute("""SELECT data FROM server_samples
            WHERE sampled_at BETWEEN %s - interval '30 seconds' AND COALESCE(%s,now())
            ORDER BY sampled_at DESC LIMIT 60""", (run["created_at"], run["finished_at"])).fetchall()
        saved = conn.execute("SELECT spans FROM visible_model_output WHERE run_id=%s", (run_id,)).fetchone()
    with runtime.lock:
        active = runtime.runs.get(str(run_id))
    spans = saved["spans"] if saved else []
    metrics = run["metadata"].get("metrics") or {}
    if active and not active.done.is_set():
        with active.lock:
            spans = list(active.display_spans)
            metrics = dict(active.timings)
    config = metrics.get("configuration") or {}
    traces = read(run_id=str(run_id), limit=300)
    steps = [{"at": event["timestamp"], "span": event.get("span_id"), **{k: event["payload"].get(k)
              for k in ("kind","name","status","duration_ms","error_type","error_detail")}}
             for event in traces["events"] if event["type"] == "trace.span"
             and event["payload"].get("kind") in {"model", "node", "tool"}]
    observations = list(metrics.get("observations", []))
    history = [r["data"] for r in samples]
    return {"observations": observations, "observationsPartial": metrics.get("observations_partial", False),
            "evidence": evidence(observations, history, run["finished_at"]),
            "decisions": metrics.get("recall_decisions", []), "queueMs": metrics.get("queue_ms"),
            "status": run["status"], "reason": run.get("stop_reason"), "error": run["error_type"],
            "started": run["created_at"], "finished": run["finished_at"],
            "configured": config.get("model"), "machine": config.get("inference_machine"),
            "calls": metrics.get("model_calls", []), "budget": metrics.get("memory_budget"), "steps": steps, "partial": traces["truncated"],
            "visible": spans, "history": history}

