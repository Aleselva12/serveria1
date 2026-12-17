from __future__ import annotations

import json
import os
import threading
import time
from collections import OrderedDict
from urllib.error import HTTPError, URLError
from urllib.request import Request

from core.infra.ollama_transport import urlopen
from core.models import get_ollama_base_url

EMBEDDING_MODEL = os.getenv("CORA_EMBEDDING_MODEL", "bge-m3").strip()
EMBEDDING_TIMEOUT_SECONDS = float(os.getenv("CORA_EMBEDDING_TIMEOUT_SECONDS", "30"))
# Interactive reads (router and recall) wait at most this long for one query vector.
QUERY_TIMEOUT_SECONDS = float(os.getenv("CORA_QUERY_EMBED_TIMEOUT_SECONDS", "0.8"))
# Keeps the embedding model loaded between messages; a cold load exceeds the query timeout.
KEEP_ALIVE = os.getenv("CORA_EMBEDDING_KEEP_ALIVE", "30m").strip()

# Cosine thresholds depend on the model: scores of different models are not comparable.
# card: minimum similarity of an approved card or note without two shared words.
# intent/margin: confidence and lead over the second area required by the intent router.
# Calibrated on Italian questions (docs/MEMORY_DESIGN.md, "Soglie per modello").
_PROFILES = {
    "nomic-embed-text": {"card": 0.72, "intent": 0.70, "margin": 0.045},
    "bge-m3": {"card": 0.44, "intent": 0.56, "margin": 0.02},
}
_FALLBACK = _PROFILES["nomic-embed-text"]


def similarity_profile(model: str | None = None) -> dict[str, float]:
    """Thresholds for the configured model; unknown models keep the strictest known values."""
    name = (model if model is not None else EMBEDDING_MODEL).strip().removesuffix(":latest")
    profile = dict(_PROFILES.get(name, _FALLBACK))
    for key in profile:
        value = os.getenv(f"CORA_EMBEDDING_{key.upper()}_THRESHOLD", "").strip()
        if value:
            profile[key] = float(value)
    return profile


def _payload(model: str, value) -> bytes:
    body = {"model": model, "input": value}
    if KEEP_ALIVE:
        body["keep_alive"] = KEEP_ALIVE
    return json.dumps(body, ensure_ascii=False).encode("utf-8")
_cache = OrderedDict()
_cache_lock = threading.Lock()


def embed_text(text: str, *, timeout: float | None = None, cached: bool = False) -> tuple[list[float] | None, str | None]:
    """Return a local Ollama embedding. Failure never destroys the source text."""
    normalized = text.strip()
    if not normalized or not EMBEDDING_MODEL:
        return None, None
    key = (get_ollama_base_url(), EMBEDDING_MODEL, normalized)
    if cached:
        with _cache_lock:
            entry = _cache.get(key)
            if entry and time.monotonic() - entry[0] < 60:
                _cache.move_to_end(key)
                return list(entry[1]), EMBEDDING_MODEL

    payload = _payload(EMBEDDING_MODEL, normalized)
    request = Request(
        f"{get_ollama_base_url().rstrip('/')}/api/embed",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=timeout if timeout is not None else EMBEDDING_TIMEOUT_SECONDS) as response:
            data = json.loads(response.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError, OSError, json.JSONDecodeError):
        return None, EMBEDDING_MODEL

    embeddings = data.get("embeddings") if isinstance(data, dict) else None
    if isinstance(embeddings, list) and embeddings and isinstance(embeddings[0], list):
        try:
            vector = [float(value) for value in embeddings[0]]
        except (TypeError, ValueError):
            return None, EMBEDDING_MODEL
        if cached:
            with _cache_lock:
                _cache[key] = (time.monotonic(), vector)
                while len(_cache) > 128:
                    _cache.popitem(last=False)
        return vector, EMBEDDING_MODEL
    return None, EMBEDDING_MODEL


def embed_batch(texts: list[str], *, timeout: float | None = None) -> list[list[float] | None]:
    """One bounded idle request; invalid batches are marked failed, never misaligned."""
    if not texts or not EMBEDDING_MODEL: return [None] * len(texts)
    request = Request(f"{get_ollama_base_url().rstrip('/')}/api/embed",
        data=_payload(EMBEDDING_MODEL, texts),
        headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urlopen(request, timeout=timeout if timeout is not None else EMBEDDING_TIMEOUT_SECONDS) as response:
            vectors = json.loads(response.read().decode())["embeddings"]
        if len(vectors) != len(texts): raise ValueError("Invalid batch size")
        return [[float(x) for x in vector] for vector in vectors]
    except (HTTPError, URLError, TimeoutError, OSError, ValueError, KeyError, TypeError):
        return [None] * len(texts)
