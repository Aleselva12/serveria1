"""Prova Cora: fixed capability probes for one model on one machine.

Each probe sends a fixed prompt to the model exactly as Cora would (local Ollama
or the owner's worker) and records only a verdict and timings. Model output text
is never stored. A trial never changes assignments, worker settings or models.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from core import native_gpu

MAX_TRIALS = 300
PROBE_TIMEOUT = 300
_lock = threading.RLock()

# Capabilities checked by the trial, in the order the page shows them.
CAPABILITIES = {
    "italiano": "Risponde in italiano",
    "istruzioni": "Segue un'istruzione esatta",
    "json": "Restituisce JSON valido",
    "strumenti": "Usa uno strumento correttamente",
}
TOOL = {"type": "function", "function": {
    "name": "library_list", "description": "Elenca i documenti di una cartella della Libreria IA",
    "parameters": {"type": "object", "properties": {"folder": {"type": "string"}}, "required": ["folder"]}}}
IT_WORDS = {"il", "la", "un", "una", "che", "per", "di", "del", "della", "con", "non", "sono", "è", "e", "al", "nel", "si", "le", "dei", "gli", "da"}
EN_WORDS = {"the", "and", "is", "of", "to", "for", "with", "that", "this", "are", "you", "it"}


def _path() -> Path:
    return Path(os.getenv("CORA_MODEL_TRIALS_FILE", "/state/model-trials.json"))


def history() -> list[dict]:
    path = _path()
    with _lock:
        if not path.is_file():
            return []
        try:
            rows = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def _save(trial: dict) -> None:
    path = _path()
    with _lock:
        rows = [r for r in history() if r.get("id") != trial["id"]]
        rows.append(trial)
        rows = rows[-MAX_TRIALS:]
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix=".model-trials-", dir=path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(rows, stream, ensure_ascii=False, indent=1)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, path)
        finally:
            if os.path.exists(name):
                os.unlink(name)


def latest(machine_id: str, model: str) -> dict | None:
    rows = [r for r in history() if r.get("machine_id") == machine_id and r.get("model") == model
            and r.get("status") in {"completed", "failed"}]
    return rows[-1] if rows else None


# --- verdicts on the model's reply (pure, unit-tested) ---------------------------

def italian(text: str) -> bool:
    words = re.findall(r"[a-zàèéìòù]+", text.lower())
    it = sum(w in IT_WORDS for w in words)
    en = sum(w in EN_WORDS for w in words)
    return len(words) >= 5 and it >= 3 and it > en


def exact_word(text: str, word: str) -> bool:
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip().strip(".!*`\"' \n").upper()
    return cleaned == word


def valid_json(text: str) -> bool:
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, re.S)
    candidate = fenced.group(1) if fenced else cleaned
    try:
        value = json.loads(candidate)
    except ValueError:
        return False
    return isinstance(value, dict) and isinstance(value.get("citta"), str) and isinstance(value.get("provincia"), str)


def tool_verdict(message: dict) -> str:
    calls = message.get("tool_calls") or []
    for call in calls:
        function = call.get("function") or {}
        arguments = function.get("arguments") or {}
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments)
            except ValueError:
                arguments = {}
        if function.get("name") == "library_list" and "client" in str(arguments.get("folder", "")).lower():
            return "pass"
    return "fail" if calls else "no_call"


# --- transport -------------------------------------------------------------------

def _declared(machine_id: str, model: str) -> dict:
    """Capabilities the model declares (Ollama /api/show), or {} when unknown."""
    if machine_id=='local' and model==native_gpu.NAME:return dict(capabilities=native_gpu.INFO['capabilities'],context_max=4096)
    try:
        if machine_id == "local":
            from urllib.request import Request

            from core.infra.ollama_transport import get_ollama_base_url, urlopen
            request = Request(get_ollama_base_url() + "/api/show", data=json.dumps({"model": model}).encode(),
                              headers={"Content-Type": "application/json"})
            with urlopen(request, timeout=10) as response:
                info = json.loads(response.read(1_000_001))
        else:
            from core.api.machines_api import _find, _worker_call
            info = _worker_call(_find(machine_id), "/model-info", {"model": model}, timeout=10)
    except Exception:
        return {}
    capabilities = info.get("capabilities") if isinstance(info, dict) else None
    metadata = info.get("model_info") if isinstance(info, dict) else None
    lengths = [v for k, v in (metadata or {}).items() if k.endswith(".context_length") and isinstance(v, int)]
    thinking = info.get("thinking") if isinstance(info,dict) else None
    values = thinking.get("values") if isinstance(thinking,dict) else None
    return {"thinking_values": values if isinstance(values,list) else [], "capabilities": capabilities if isinstance(capabilities, list) else None,
            "context_max": min(lengths) if lengths else None}


class Unsupported(Exception):
    """The provider refused the request shape (for example tools on a model without them)."""


def _chat(machine_id: str, payload: dict) -> dict:
    if machine_id == "local":
        if payload['model']==native_gpu.NAME:return native_gpu.chat(payload)
        from urllib.error import HTTPError
        from urllib.request import Request

        from core.infra.ollama_transport import get_ollama_base_url, urlopen
        request = Request(get_ollama_base_url() + "/api/chat", data=json.dumps({**payload, "stream": False}).encode(),
                          headers={"Content-Type": "application/json"})
        try:
            with urlopen(request, timeout=PROBE_TIMEOUT) as response:
                return json.loads(response.read(2_000_001))
        except HTTPError as error:
            if error.code == 400:
                raise Unsupported() from error
            raise
    from core.api.machines_api import _find, _settings, _worker_call
    machine = _find(machine_id)
    if not _settings(machine)["enabled"]:
        raise RuntimeError("Worker spento: accendilo in Macchine prima della prova.")
    return _worker_call(machine, "/chat", {**payload, "stream": False}, timeout=PROBE_TIMEOUT + 15)


def _metrics(reply: dict) -> dict:
    def rate(count, duration):
        return round(count / (duration / 1e9), 2) if isinstance(count, int) and isinstance(duration, int) and duration > 0 else None
    return {"generation_tps": rate(reply.get("eval_count"), reply.get("eval_duration")),
            "prompt_tps": rate(reply.get("prompt_eval_count"), reply.get("prompt_eval_duration")),
            "load_s": round(reply["load_duration"] / 1e9, 1) if isinstance(reply.get("load_duration"), int) else None,
            "total_s": round(reply["total_duration"] / 1e9, 1) if isinstance(reply.get("total_duration"), int) else None}


# --- the trial -------------------------------------------------------------------

def run_trial(machine_id: str, model: str, machine_name: str, *, chat=_chat, declared=_declared, checkpoint=lambda: None) -> dict:
    trial = {"id": str(uuid4()), "machine_id": machine_id, "machine_name": machine_name, "model": model,
             "started_at": datetime.now(UTC).isoformat(), "status": "running", "results": {}, "metrics": {}}
    _save(trial)
    info = declared(machine_id, model)
    trial["declared"] = info
    capabilities = info.get("capabilities")
    thinking = isinstance(capabilities, list) and "thinking" in capabilities
    base = {"model": model, "keep_alive": "2m", "options": {"num_ctx": 4096, "temperature": 0}}
    if thinking:
        modes = info.get("thinking_values") or []
        # Some templates cannot turn thinking off. Prefer the least costly supported mode.
        base["think"] = next((v for v in (False,"off","low",True) if v in modes), modes[0] if modes else False)
    reasoning = base.get("think",False) not in (False,"off")
    trial["protocol"] = {"version":2,"think":base.get("think"),"context":4096}

    def ask(content, *, extra=None, predict=160):
        checkpoint()
        payload = {**base, "messages": [{"role": "user", "content": content}],
                   "options": {**base["options"], "num_predict": predict}, **(extra or {})}
        budget = 1536 if reasoning else predict
        for limit in (budget, 3072 if reasoning else max(512,2*budget)):
            payload["options"]["num_predict"] = limit
            reply = chat(machine_id, payload)
            if reply.get("done_reason") not in ("length","max_tokens"):
                return reply
            checkpoint()
        error = RuntimeError()
        error.detail = "Risposta troncata anche al secondo tentativo. Prova inconclusiva."
        raise error

    def record(name, status, detail):
        trial["results"][name] = {"status": status, "detail": detail}
        _save(trial)

    monitor=native_gpu.Monitor(model) if native_gpu.SOCK and machine_id=='local' and chat is _chat else None
    try:
        if monitor:monitor.start()
        reply = ask("In due o tre frasi: a cosa serve un preventivo per un cliente?")
        trial["metrics"] = _metrics(reply)
        text = (reply.get("message") or {}).get("content") or ""
        record("italiano", "pass" if italian(text) else "fail",
               "Risposta in italiano" if italian(text) else ("Risposta vuota" if not text.strip() else "Risposta non in italiano o troppo breve"))

        reply = ask("Rispondi soltanto con la parola CONFERMATO, senza altro testo.", predict=20)
        ok = exact_word((reply.get("message") or {}).get("content") or "", "CONFERMATO")
        record("istruzioni", "pass" if ok else "fail", "Istruzione seguita alla lettera" if ok else "Ha aggiunto o cambiato testo")

        reply = ask('Rispondi solo con un oggetto JSON con le chiavi "citta" e "provincia" per la città di Brescia.', predict=80)
        ok = valid_json((reply.get("message") or {}).get("content") or "")
        record("json", "pass" if ok else "fail", "JSON valido con le chiavi richieste" if ok else "JSON assente, non valido o senza le chiavi")

        if isinstance(capabilities, list) and "tools" not in capabilities:
            record("strumenti", "unsupported", "Il modello dichiara di non supportare gli strumenti")
        else:
            try:
                reply = ask("Elenca i documenti nella cartella clienti della Libreria.", extra={"tools": [TOOL]}, predict=200)
                verdict = tool_verdict(reply.get("message") or {})
                record("strumenti", "pass" if verdict == "pass" else "fail",
                       {"pass": "Chiamata allo strumento corretta", "fail": "Strumento chiamato con dati sbagliati",
                        "no_call": "Ha risposto senza usare lo strumento"}[verdict])
            except Unsupported:
                record("strumenti", "unsupported", "Il provider rifiuta gli strumenti per questo modello")
        trial["status"] = "completed"
    except Exception as error:
        trial["status"] = "failed"
        trial["error"] = str(getattr(error, "detail", "") or type(error).__name__)[:200]
    if monitor:
        trial['gpu']=monitor.finish()
        if not trial['gpu']['verified']:
            trial['status']='failed'
            trial['error']='GPU non verificata. Controllare disponibilità e attività prima di riprovare. '+trial.get('error','')
    trial["finished_at"] = datetime.now(UTC).isoformat()
    _save(trial)
    return trial


def summary(trial: dict | None) -> dict | None:
    if not trial:
        return None
    return {key: trial.get(key) for key in ("id", "status", "started_at", "finished_at", "results", "metrics", "error", "declared", "gpu", "protocol")}
