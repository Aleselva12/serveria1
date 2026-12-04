"""Cora worker HTTP bridge for Windows-host Ollama.

Only GET /health is public to the tailnet. Model inventory and inference require
a high-entropy secret known to the Cora backend. This container has no GPU,
Docker socket, shell endpoint, or host file mounts; Ollama runs on Windows.
"""
from __future__ import annotations

import hmac
import json
import os
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

PORT = int(os.getenv("CORA_WORKER_PORT", "8765"))
BASE = os.getenv("CORA_OLLAMA_BASE_URL", "http://host.docker.internal:11434").rstrip("/")
TOKEN = os.getenv("CORA_WORKER_TOKEN", "")
MAX_BODY = 1_000_000
_inference_slot = threading.BoundedSemaphore(value=1)
# One download at a time, requested by Cora's owner from the Modelli IA page.
_pull_lock = threading.Lock()
_pull_state: dict = {"status": "idle", "model": None, "phase": None, "completed": None, "total": None, "error": None}
PULL_NAME = re.compile(r"^(?:[a-z0-9][a-z0-9._-]{0,80}(?::[A-Za-z0-9._-]{1,60})?|"
                       r"hf\.co/[A-Za-z0-9._-]{1,96}/[A-Za-z0-9._-]{1,96}(?::[A-Za-z0-9._-]{1,40})?)$")
# An explicit local host URL, never a URL supplied by remote callers.
if not (BASE.startswith("http://host.docker.internal:") or
        BASE.startswith("http://127.0.0.1:")):
    raise SystemExit("CORA_OLLAMA_BASE_URL deve usare host.docker.internal oppure localhost")


def ollama(path: str, payload: dict | None = None, timeout: int = 5) -> dict:
    url = BASE + path
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = Request(url, data=data, headers={"Content-Type": "application/json"})
    with build_opener(ProxyHandler({})).open(request, timeout=timeout) as response:
        raw = response.read(1_000_001)
    if len(raw) > 1_000_000:
        raise ValueError("Risposta Ollama troppo grande")
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError("Risposta Ollama non valida")
    return value


def _pull(model: str) -> None:
    request = Request(BASE + "/api/pull", data=json.dumps({"model": model, "stream": True}).encode("utf-8"),
                      headers={"Content-Type": "application/json"})
    last = ""
    try:
        with build_opener(ProxyHandler({})).open(request, timeout=None) as response:
            for line in response:
                row = json.loads(line)
                if row.get("error"):
                    raise RuntimeError(str(row["error"])[:200])
                last = str(row.get("status") or last)
                with _pull_lock:
                    _pull_state.update(phase=last[:80], completed=row.get("completed"), total=row.get("total"))
        with _pull_lock:
            _pull_state.update(status="completed" if last == "success" else "failed",
                               error=None if last == "success" else "Ollama non ha confermato la fine del download")
    except Exception as error:
        with _pull_lock:
            _pull_state.update(status="failed", error=str(error)[:200] or type(error).__name__)


def installed_models() -> list[dict]:
    raw = ollama("/api/tags", timeout=4)
    result = []
    for item in raw.get("models", [])[:100]:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        size = item.get("size")
        if isinstance(name, str) and 0 < len(name) <= 180 and isinstance(size, int):
            result.append({"name": name, "size_bytes": size})
    return result


class Handler(BaseHTTPRequestHandler):
    server_version = "CoraWorker/3"
    def log_message(self, format, *args):
        # Avoid logging bearer credentials, model prompts and output.
        return

    def send_json(self, status: int, data: dict):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def allowed(self) -> bool:
        expected = TOKEN.encode()
        incoming = self.headers.get("X-Cora-Worker-Token", "").encode()
        return len(expected) >= 32 and hmac.compare_digest(expected, incoming)

    def do_GET(self):
        if self.path == "/health":
            self.send_json(200, {"status": "ready", "protocol": "cora-worker-v1",
                 "capabilities": ["ollama-bridge", "agent-chat", "model-pull"] if len(TOKEN) >= 32 else [],
                 "execution_enabled": False,
                 "inference_backend": "windows-ollama",
                 "authorization_configured": len(TOKEN) >= 32})
            return
        if not self.allowed():
            self.send_json(403, {"detail": "Worker non autorizzato o non configurato"})
            return
        if self.path == "/pull-status":
            with _pull_lock:
                self.send_json(200, dict(_pull_state))
            return
        if self.path == "/models":
            try:
                self.send_json(200, {"models": installed_models(), "backend": "windows-ollama",
                                    "reachable": True, "agent_chat": True})
            except (OSError, TimeoutError, HTTPError, URLError, ValueError):
                self.send_json(503, {"models": [], "reachable": False,
                                     "detail": "Ollama Windows non raggiungibile dal container"})
            return
        self.send_json(404, {"detail": "Endpoint non disponibile"})

    def do_POST(self):
        if not self.allowed():
            self.send_json(403, {"detail": "Worker non autorizzato o non configurato"})
            return
        if self.path == "/pull":
            try:
                size = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(size)) if 0 < size <= 4096 else {}
                model = body.get("model") if isinstance(body, dict) else None
                if not isinstance(model, str) or not PULL_NAME.fullmatch(model):
                    raise ValueError("Nome modello non valido")
            except (ValueError, TypeError, json.JSONDecodeError):
                self.send_json(422, {"detail": "Nome modello non valido"})
                return
            with _pull_lock:
                if _pull_state["status"] == "running":
                    self.send_json(409, {"detail": "Un download è già in corso sul PC"})
                    return
                _pull_state.update(status="running", model=model, phase="avvio", completed=None, total=None, error=None)
            threading.Thread(target=_pull, args=(model,), daemon=True).start()
            self.send_json(202, {"status": "running", "model": model})
            return
        if self.path not in {"/generate", "/chat", "/model-info"}:
            self.send_json(405, {"detail": "Nessun comando remoto supportato"})
            return
        if not _inference_slot.acquire(blocking=False):
            self.send_json(429, {"detail": "Worker occupato: una inferenza per volta"})
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= MAX_BODY:
                self.send_json(413, {"detail": "Richiesta troppo grande"})
                return
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                raise ValueError("Corpo non valido")
            model = body.get("model")
            if not isinstance(model, str) or not 0 < len(model) <= 180:
                raise ValueError("Modello non valido")
            if self.path == "/chat":
                messages = body.get("messages")
                if not isinstance(messages, list) or not 0 < len(messages) <= 400 or not all(
                        isinstance(m, dict) and m.get('role') in {'system', 'user', 'assistant', 'tool'}
                        for m in messages):
                    raise ValueError("Messaggi non validi")
            elif self.path == "/generate":
                prompt = body.get("prompt")
                if not isinstance(prompt, str) or not 0 < len(prompt) <= 10000:
                    raise ValueError("Testo non valido")
            # Reject model names other than those already downloaded.
            if model not in {m["name"] for m in installed_models()}:
                self.send_json(422, {"detail": "Il modello non è installato sul PC"})
                return
            if self.path == '/model-info':
                info = ollama('/api/show', {'model': model}, timeout=5)
                # Do not expose bundled system prompts, templates or model files.
                self.send_json(200, {key:info[key] for key in ('capabilities','thinking','model_info') if key in info})
                return
            if self.path == "/chat":
                payload = {key: value for key, value in body.items()
                           if key in {'model', 'messages', 'tools', 'options', 'format', 'think', 'keep_alive', 'logprobs', 'top_logprobs'}}
                reply = ollama('/api/chat', {**payload, 'stream': False}, timeout=300)
                self.send_json(200, reply)
            else:
                reply = ollama("/api/generate", {
                    "model": model, "prompt": prompt,
                    "stream": False, "keep_alive": "1m",
                    "options": {"num_ctx": 4096, "num_predict": 256},
                }, timeout=300)
                self.send_json(200, {"model": model, "actual_model": reply.get("model"), "done": reply.get("done") is True,
                     "response": str(reply.get("response") or "")[:20_000],
                     "total_duration": reply.get("total_duration"),
                     "eval_count": reply.get("eval_count"),
                     "eval_duration": reply.get("eval_duration")})
        except (OSError, TimeoutError, HTTPError, URLError):
            self.send_json(503, {"detail": "Ollama non raggiungibile o modello non avviato"})
        except (ValueError, TypeError, json.JSONDecodeError):
            self.send_json(422, {"detail": "Richiesta di inferenza non valida"})
        finally:
            _inference_slot.release()


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
