"""Models hub (Impostazioni › Modelli IA): roles, machines, installed models,
Prova Cora results and real usage in one read. Choices stay manual: this API
never changes an assignment or a worker setting by itself."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

router = APIRouter(prefix="/api/v1/models", tags=["Modelli"])

# Agent roles shown in "In uso". All of them call tools during normal work.
ROLE_LABELS = {
    "supervisor": "Supervisor (chat)",
    "programmer_agent": "Programmatore",
    "local_research_agent": "Ricerca locale",
    "email_quotes_agent": "Email e preventivi",
    "audio_agent": "Audio (note e analisi)",
    "structure_agent": "Struttura",
}


def _usage() -> dict:
    """Runs per (machine, model) from the stored run configuration; no prompts or outputs."""
    try:
        from core.infra.database import db_connection
        with db_connection(ensure_schema=False) as conn:
            rows = conn.execute("""
                SELECT metadata->'metrics'->'configuration'->>'model' AS model,
                       COALESCE(metadata->'metrics'->'configuration'->>'inference_machine', 'local') AS machine,
                       status, error_type, count(*) AS n, max(created_at) AS last
                FROM runtime_runs
                WHERE metadata->'metrics'->'configuration'->>'model' IS NOT NULL
                GROUP BY 1, 2, 3, 4""").fetchall()
    except Exception:
        return {}
    usage: dict = {}
    for row in rows:
        entry = usage.setdefault((row["machine"], row["model"]), {"runs": 0, "completed": 0, "failed": 0, "errors": {}, "last_used": None})
        entry["runs"] += row["n"]
        if row["status"] == "completed":
            entry["completed"] += row["n"]
        elif row["status"] in {"failed", "timed_out", "interrupted"}:
            entry["failed"] += row["n"]
            if row["error_type"]:
                entry["errors"][row["error_type"]] = entry["errors"].get(row["error_type"], 0) + row["n"]
        last = row["last"].isoformat() if row["last"] else None
        if last and (entry["last_used"] is None or last > entry["last_used"]):
            entry["last_used"] = last
    return usage


def _model_row(machine_id: str, name: str, size, usage: dict, *, running=None, declared=None) -> dict:
    from core.model_trials import _declared, latest, summary
    return {"name": name, "size": size, "running": running,
            "declared": declared if declared is not None else _declared(machine_id, name),
            "last_trial": summary(latest(machine_id, name)),
            "usage": usage.get((machine_id, name))}


def _machines(usage: dict) -> list[dict]:
    from core.api.machines_api import _read, _settings, _worker_call
    from core.models import list_ollama_models
    machines = []
    try:
        local = [dict(_model_row("local", m["name"], m["size"], usage, running=m["running"]), digest=m.get("digest")) for m in list_ollama_models()]
        import psutil
        machines.append({"id": "local", "name": "Server Cora (Ollama e llama.cpp)", "kind": "server",
                         "enabled": True, "reachable": True, "models": local,
                         "memory_bytes": psutil.virtual_memory().total})
    except Exception:
        machines.append({"id": "local", "name": "Server Cora (Ollama e llama.cpp)", "kind": "server",
                         "enabled": True, "reachable": False, "models": [],
                         "detail": "Ollama del server non raggiungibile."})
    for machine in _read():
        settings = _settings(machine)
        row = {"id": machine["id"], "name": machine.get("name") or "Worker", "kind": "worker",
               "enabled": settings["enabled"], "reachable": False, "models": []}
        if not settings["enabled"]:
            row["detail"] = "Worker spento: accendi il PC, Docker e Ollama, poi attivalo in Sistema › Macchine."
        else:
            try:
                listed = _worker_call(machine, "/models")
                row["reachable"] = listed.get("reachable", True) is not False
                row["models"] = [_model_row(machine["id"], m["name"], m.get("size_bytes"), usage)
                                 for m in listed.get("models", []) if isinstance(m, dict) and m.get("name")]
            except HTTPException as error:
                row["detail"] = str(error.detail)
        machines.append(row)
    return machines


def _warnings(model_row: dict | None, needs_tools: bool) -> list[str]:
    if model_row is None:
        return ["Modello non trovato tra quelli installati sulla macchina scelta."]
    warnings = []
    capabilities = (model_row.get("declared") or {}).get("capabilities")
    tools = ((model_row.get("last_trial") or {}).get("results") or {}).get("strumenti", {}).get("status")
    if needs_tools and isinstance(capabilities, list) and "tools" not in capabilities:
        warnings.append("Il modello non supporta gli strumenti: le funzioni di questo agente che li usano non partiranno.")
    elif needs_tools and tools in {"fail", "unsupported"}:
        warnings.append("Ha fallito la Prova Cora sugli strumenti.")
    if model_row.get("last_trial") is None:
        warnings.append("Mai provato con la Prova Cora su questa macchina.")
    return warnings


@router.get("/hub")
def hub():
    from core.agent_models import ROLES, bindings
    from core.model_trials import CAPABILITIES
    from core.models import get_default_model_name, resolve_model
    usage = _usage()
    machines = _machines(usage)
    by_machine = {m["id"]: m for m in machines}
    assigned = bindings()
    from core import model_checks, model_evidence
    observed = model_evidence.observations()
    probes = model_checks.read("model-role-checks.json")
    pair = model_checks.comparison(model_checks.read("model-pair.json"), by_machine.get("local", {}).get("models", []))
    roles = []
    for agent_id, label in ROLE_LABELS.items():
        role = ROLES[agent_id]
        resolved = resolve_model(role)
        machine = by_machine.get(resolved["machine_id"])
        model_row = next((m for m in (machine or {}).get("models", []) if m["name"] == resolved["model"]), None)
        roles.append({"agent_id": agent_id, "role": role, "label": label, "needs_tools": True,
                      "model": resolved["model"], "machine_id": resolved["machine_id"],
                      "machine_name": (machine or {}).get("name", "Worker non registrato"),
                      "source": "assegnato" if role in assigned else "modello generale",
                      "details": model_row,
                      "evidence": model_checks.evidence(resolved, (model_row or {}).get("digest"), observed, probes),
                      "warnings": _warnings(model_row, True) if machine and machine.get("reachable") else
                      ["Macchina non raggiungibile: capacità e prove non leggibili ora."]})
    return {"comparison": pair, "roles": roles, "machines": machines, "general_model": get_default_model_name("supervisor"),
            "capabilities": CAPABILITIES}


class TrialRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    machine_id: str = Field(min_length=1, max_length=100)
    model: str = Field(min_length=1, max_length=180)


@router.post("/trials", status_code=202)
def start_trial(request: TrialRequest):
    from core.api.machines_api import _find, _settings, _worker_call
    from core.model_trials import run_trial
    from core.models import list_ollama_models
    from core.runtime import checkpoint, runtime
    if request.machine_id == "local":
        name = "Server Cora (Ollama e llama.cpp)"
        if request.model not in {m["name"] for m in list_ollama_models()}:
            raise HTTPException(422, "Modello non installato nell'Ollama del server.")
    else:
        machine = _find(request.machine_id)
        if not _settings(machine)["enabled"]:
            raise HTTPException(409, "Worker spento: attivalo in Sistema › Macchine prima della prova.")
        if request.model not in {m.get("name") for m in _worker_call(machine, "/models").get("models", [])}:
            raise HTTPException(422, "Modello non installato sul worker.")
        name = machine.get("name") or "Worker"

    def work(run):
        return run_trial(request.machine_id, request.model, name, checkpoint=checkpoint)
    try:
        run = runtime.submit("model-trial:" + request.machine_id + ":" + request.model, work,
                             kind="model_trial", target="model_trial")
    except (ValueError, RuntimeError) as error:
        raise HTTPException(409, str(error)) from error
    return {"run_id": run.id}


@router.get("/trials")
def trials(machine_id: str = "", model: str = ""):
    from core.model_trials import history, summary
    rows = [r for r in history() if (not machine_id or r.get("machine_id") == machine_id)
            and (not model or r.get("model") == model)]
    return {"trials": [dict(summary(r), machine_id=r.get("machine_id"), model=r.get("model"),
                            machine_name=r.get("machine_name")) for r in reversed(rows[-50:])]}


# --- Catalogo (fase 2) ------------------------------------------------------------

def _catalog_error(error: Exception) -> HTTPException:
    if isinstance(error, ValueError):
        return HTTPException(422, str(error))
    return HTTPException(503, "Fonte pubblica non raggiungibile dal server: riprova più tardi.")


@router.get("/catalog")
def catalog(view: str = "apprezzati", q: str = "", unfiltered: bool = False):
    from core.model_catalog import catalog as load
    try:
        return load(view, q.strip()[:80], include_unfiltered=unfiltered)
    except Exception as error:
        raise _catalog_error(error) from error


@router.get("/catalog/hf/{owner}/{repo}")
def catalog_hf(owner: str, repo: str):
    from core.model_catalog import hf_details
    try:
        return hf_details(owner + "/" + repo)
    except Exception as error:
        raise _catalog_error(error) from error


@router.get("/catalog/ollama/{name}/tags")
def catalog_ollama_tags(name: str):
    from core.model_catalog import ollama_tags
    try:
        return {"tags": ollama_tags(name)}
    except Exception as error:
        raise _catalog_error(error) from error


class DownloadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    machine_id: str = Field(min_length=1, max_length=100)
    model: str = Field(min_length=1, max_length=200)
    size: int | None = Field(default=None,gt=0,le=800*1024**3)


@router.post("/downloads", status_code=202)
def start_download(request: DownloadRequest):
    from core.model_downloads import start
    try:
        from core.model_garage import SOCKET, enqueue
        if SOCKET and request.machine_id=="local":
            return enqueue("download",request.model,request.size)
        return start(request.machine_id, request.model)
    except ValueError as error:
        raise HTTPException(409, str(error)) from error


@router.get("/downloads")
def downloads():
    from core.model_downloads import jobs
    return {"downloads": jobs()}


# --- Trascrizione (Whisper) -------------------------------------------------

class WhisperChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str = Field(min_length=1, max_length=40)


@router.get("/whisper")
def whisper():
    from core import whisper_models
    return whisper_models.status()


@router.post("/whisper/downloads", status_code=202)
def whisper_download(body: WhisperChoice):
    from core import whisper_models
    try:
        return whisper_models.start_download(body.model)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    except RuntimeError as error:
        raise HTTPException(409, str(error)) from error


@router.put("/whisper/active")
def whisper_activate(body: WhisperChoice):
    from audio_agent import audio_tools
    from core import whisper_models
    from core.runtime import runtime
    # Same rule as "Ricarica motore Whisper": never swap during a running job.
    if not runtime.slot.acquire(blocking=False):
        raise HTTPException(409, "Attendi il termine dell'esecuzione attiva prima di cambiare il modello di trascrizione.")
    try:
        row = whisper_models.activate(body.model)
        audio_tools._load_whisper_model.cache_clear()
        audio_tools._loaded_whisper_configuration = None
    except ValueError as error:
        raise HTTPException(422, "Modello non attivato: " + str(error)) from error
    finally:
        runtime.slot.release()
    return {"active": row, "note": "Attivo dalla prossima trascrizione; nessun riavvio necessario."}


class GarageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: str = Field(max_length=30)
    model: str = Field(default="",max_length=200)
    size: int | None = Field(default=None,gt=0,le=800*1024**3)
    confirm: bool = False

@router.get("/garage")
def garage():
    from core.model_garage import snapshot
    return snapshot()

@router.post("/garage",status_code=202)
def garage_action(body: GarageRequest):
    from core.model_garage import enqueue
    try:return enqueue(body.action,body.model,body.size,body.confirm)
    except ValueError as e:raise HTTPException(409,str(e)) from e
    except OSError as e:raise HTTPException(503,"Garage non raggiungibile") from e
