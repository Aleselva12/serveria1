"""Owner-requested model downloads on the server's Ollama or on a worker.

One download at a time per machine. A download never deletes a model, never
changes an assignment and never selects the new model anywhere.
"""
from __future__ import annotations

import json
import re
import threading
import time
from datetime import UTC, datetime
from urllib.request import Request
from uuid import uuid4

# Ollama library names ("qwen3:8b") or GGUF repositories on Hugging Face
# ("hf.co/owner/repo:Q4_K_M"), the two forms Ollama can pull.
MODEL_NAME = re.compile(r"^(?:[a-z0-9][a-z0-9._-]{0,80}(?::[A-Za-z0-9._-]{1,60})?|"
                        r"hf\.co/[A-Za-z0-9._-]{1,96}/[A-Za-z0-9._-]{1,96}(?::[A-Za-z0-9._-]{1,40})?)$")
_lock = threading.RLock()
_jobs: dict[str, dict] = {}


def jobs() -> list[dict]:
    with _lock:
        return sorted((dict(j) for j in _jobs.values()), key=lambda j: j["started_at"], reverse=True)[:20]


def _update(job_id: str, **fields) -> None:
    with _lock:
        _jobs[job_id].update(fields)


def _pull_local(job_id: str, model: str) -> None:
    from core.infra.ollama_transport import get_ollama_base_url, urlopen
    request = Request(get_ollama_base_url().rstrip("/") + "/api/pull",
                      data=json.dumps({"model": model, "stream": True}).encode(),
                      headers={"Content-Type": "application/json"}, method="POST")
    last = ""
    with urlopen(request, timeout=None) as response:
        for line in response:
            row = json.loads(line)
            from core.model_garage import SOCKET
            if SOCKET and isinstance(row.get("total"),int):
                import shutil
                remaining=max(0,row["total"]-(row.get("completed") or 0))
                if shutil.disk_usage("/state").free-remaining<150*1024**3:
                    raise RuntimeError("Riserva SSD di 150 GiB. Download interrotto.")
            if row.get("error"):
                raise RuntimeError(str(row["error"])[:200])
            last = str(row.get("status") or last)
            if isinstance(row.get("total"), int) and isinstance(row.get("completed"), int) and row["total"]:
                _update(job_id, phase=last[:80], completed_bytes=row["completed"], total_bytes=row["total"])
            else:
                _update(job_id, phase=last[:80])
    if last != "success":
        raise RuntimeError("Ollama non ha confermato la fine del download.")


def _pull_worker(job_id: str, machine: dict, model: str) -> None:
    from core.api.machines_api import _worker_call
    _worker_call(machine, "/pull", {"model": model}, timeout=20)
    while True:
        time.sleep(3)
        state = _worker_call(machine, "/pull-status", timeout=10)
        if state.get("model") != model:
            raise RuntimeError("Il worker sta scaricando un altro modello.")
        _update(job_id, phase=str(state.get("phase") or "")[:80],
                completed_bytes=state.get("completed"), total_bytes=state.get("total"))
        if state.get("status") == "completed":
            return
        if state.get("status") == "failed":
            raise RuntimeError(str(state.get("error") or "Download non riuscito sul worker.")[:200])


def start(machine_id: str, model: str, *, managed=False) -> dict:
    if machine_id == "local" and not managed:
        from core.model_garage import SOCKET
        if SOCKET:raise ValueError("Seleziona la versione nel catalogo per controllare lo spazio.")
    if not MODEL_NAME.fullmatch(model):
        raise ValueError("Nome del modello non valido.")
    machine = None
    name = "Server Cora (Ollama locale)"
    if machine_id != "local":
        from core.api.machines_api import _find, _settings
        machine = _find(machine_id)
        if not _settings(machine)["enabled"]:
            raise ValueError("Worker spento: accendilo in Sistema › Macchine prima di scaricare.")
        name = machine.get("name") or "Worker"
    with _lock:
        if any(j["machine_id"] == machine_id and j["status"] == "running" for j in _jobs.values()):
            raise ValueError("Su questa macchina c'è già un download in corso.")
        job = {"id": str(uuid4()), "machine_id": machine_id, "machine_name": name, "model": model, "status": "running",
               "phase": "in coda", "completed_bytes": None, "total_bytes": None,
               "started_at": datetime.now(UTC).isoformat(), "finished_at": None, "error": None}
        _jobs[job["id"]] = job

    def work():
        try:
            if machine is None:
                _pull_local(job["id"], model)
            else:
                _pull_worker(job["id"], machine, model)
            _update(job["id"], status="completed", phase="completato")
        except Exception as error:
            detail = getattr(error, "detail", None) or str(error) or type(error).__name__
            _update(job["id"], status="failed", error=str(detail)[:200])
        finally:
            _update(job["id"], finished_at=datetime.now(UTC).isoformat())
    threading.Thread(target=work, daemon=True, name="cora-model-download").start()
    return dict(job)
