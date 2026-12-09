"""Whisper models for transcription (Impostazioni › Modelli IA › Trascrizione).

The owner downloads public faster-whisper models into a local library and picks
the active one. Each download is pinned to an immutable revision and checked
with SHA-256 (audio_agent.model_setup). Transcription runs only on the server:
audio never leaves it and the desktop worker does not transcribe.

Nothing here runs on its own: no automatic download, no automatic switch.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
from datetime import UTC, datetime
from pathlib import Path

# Multilingual models only (Italian audio). Sizes are the published
# CTranslate2 files; speeds are estimates for the server's CPU (int8, 4
# threads) relative to "small", which was measured on 04/12/2026.
CATALOG: dict[str, dict] = {
    "tiny": {"label": "Tiny", "disk_mb": 75, "ram_gb": 0.5, "hour_minutes": 15,
             "quality": "Scarsa in italiano: solo per prove veloci."},
    "base": {"label": "Base", "disk_mb": 145, "ram_gb": 0.7, "hour_minutes": 25,
             "quality": "Bassa: sbaglia spesso nomi e parole tecniche."},
    "small": {"label": "Small", "disk_mb": 484, "ram_gb": 1.2, "hour_minutes": 60, "measured": True,
              "quality": "Discreta. Provata su una registrazione reale: comprensibile ma con errori."},
    "medium": {"label": "Medium", "disk_mb": 1530, "ram_gb": 2.5, "hour_minutes": 150,
               "quality": "Buona: molti meno errori di small."},
    "large-v3-turbo": {"label": "Large v3 Turbo", "disk_mb": 1620, "ram_gb": 3.0, "hour_minutes": 120,
                       "quality": "Molto buona, vicina a large-v3 e più veloce."},
    "large-v3": {"label": "Large v3", "disk_mb": 3090, "ram_gb": 5.0, "hour_minutes": 300,
                 "quality": "La migliore, ma molto lenta su questo server."},
}
MANIFEST = "cora-model.json"
_lock = threading.RLock()
_job: dict | None = None


def library() -> Path:
    configured = os.getenv("CORA_WHISPER_LIBRARY")
    if configured:
        return Path(configured)
    legacy = Path(os.getenv("CORA_WHISPER_MODEL", "./models/whisper"))
    return (legacy.parent if legacy.is_absolute() else Path("./models")) / "whisper-library"


def _active_file() -> Path:
    return library() / "active.json"


def _manifest(path: Path) -> dict | None:
    try:
        data = json.loads((path / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    files = ("model.bin", "config.json", "tokenizer.json")
    if not isinstance(data, dict) or not isinstance(data.get("model"), str) or \
            not all((path / name).is_file() for name in files):
        return None
    return data


def configured_path() -> str:
    """Model directory (or faster-whisper name) the transcription engine loads."""
    try:
        chosen = json.loads(_active_file().read_text(encoding="utf-8")).get("path")
        if isinstance(chosen, str) and _manifest(Path(chosen)):
            return chosen
    except (OSError, ValueError, AttributeError):
        pass
    return os.getenv("CORA_WHISPER_MODEL", "small")


def installed() -> list[dict]:
    """Prepared models: the original Docker-configured one plus the library."""
    rows, seen = [], set()
    candidates = [Path(os.getenv("CORA_WHISPER_MODEL", "small"))]
    if library().is_dir():
        candidates += sorted(p for p in library().iterdir() if p.is_dir() and not p.name.startswith("."))
    for path in candidates:
        manifest = _manifest(path) if path.is_dir() else None
        if manifest and manifest["model"] not in seen:
            seen.add(manifest["model"])
            size = sum(f.stat().st_size for f in path.iterdir() if f.is_file())
            rows.append({"model": manifest["model"], "path": str(path), "size_bytes": size,
                         "revision": manifest.get("revision")})
    return rows


def _partial_bytes() -> int:
    total = 0
    for folder in library().glob(".whisper-prepare-*"):
        total += sum(f.stat().st_size for f in folder.rglob("*") if f.is_file())
    return total


def status() -> dict:
    from audio_agent.audio_tools import transcription_configuration
    active = configured_path()
    by_model = {row["model"]: row for row in installed()}
    with _lock:
        job = dict(_job) if _job else None
    if job and job["status"] == "running":
        job["downloaded_bytes"] = _partial_bytes()
    loaded = transcription_configuration().get("loaded")
    models = []
    for name, info in CATALOG.items():
        row = by_model.get(name)
        models.append({"model": name, **info, "measured": info.get("measured", False),
                       "installed": row is not None, "path": row["path"] if row else None,
                       "size_bytes": row["size_bytes"] if row else None,
                       "active": row is not None and row["path"] == active})
    return {"models": models, "active_path": active, "loaded": loaded, "download": job,
            "note": "La trascrizione gira solo sul server: l'audio non esce mai e il worker desktop non trascrive."}


def _download(name: str) -> None:
    global _job
    try:
        library().mkdir(parents=True, exist_ok=True)
        manifest = _run_prepare(name, library() / name)
        with _lock:
            _job.update(status="completed", revision=manifest["revision"],
                        finished_at=datetime.now(UTC).isoformat())
    except Exception as error:  # reported to the owner, never retried silently
        with _lock:
            _job.update(status="failed", error=str(error)[:300] or type(error).__name__,
                        finished_at=datetime.now(UTC).isoformat())


def _run_prepare(name: str, destination: Path) -> dict:
    """Download in a child process: only that process may reach Hugging Face.

    The API keeps HF_HUB_OFFLINE=1 so transcription can never fetch anything;
    the same switch is lifted only here, as deploy/manage.py audio-model does.
    """
    env = {**os.environ, "HF_HUB_OFFLINE": "0"}
    result = subprocess.run(
        [sys.executable, "-m", "audio_agent.model_setup", "--model", name, "--destination", str(destination)],
        cwd=Path(__file__).resolve().parents[1], env=env, capture_output=True, text=True, timeout=3 * 3600)
    if result.returncode != 0:
        lines = [line for line in (result.stderr or result.stdout).strip().splitlines() if line.strip()]
        raise RuntimeError(lines[-1][:300] if lines else f"Preparazione terminata con codice {result.returncode}.")
    for line in reversed(result.stdout.strip().splitlines()):
        try:
            manifest = json.loads(line)
        except ValueError:
            continue
        if isinstance(manifest, dict) and manifest.get("status") == "prepared":
            return manifest
    raise RuntimeError("La preparazione non ha confermato il modello scaricato.")


def start_download(requested_name: str) -> dict:
    global _job
    # Use a catalog key for filesystem paths and the background download.
    name = next((model for model in CATALOG if model == requested_name), None)
    if name is None:
        raise ValueError("Modello Whisper non previsto.")
    if any(row["model"] == name for row in installed()):
        raise ValueError("Modello già scaricato.")
    if (library() / name).exists():
        raise ValueError("Cartella del modello già presente ma incompleta: contatta l'assistenza prima di riprovare.")
    with _lock:
        if _job and _job["status"] == "running":
            raise RuntimeError("È già in corso il download di " + _job["model"] + ".")
        _job = {"model": name, "status": "running", "error": None, "expected_bytes": CATALOG[name]["disk_mb"] * 1_000_000,
                "started_at": datetime.now(UTC).isoformat(), "finished_at": None}
        threading.Thread(target=_download, args=(name,), daemon=True, name="whisper-download").start()
        return dict(_job)


def activate(name: str) -> dict:
    """Make an installed model the active one. Checks every file's SHA-256 first."""
    from audio_agent.model_setup import verify
    row = next((r for r in installed() if r["model"] == name), None)
    if row is None:
        raise ValueError("Modello Whisper non scaricato.")
    verify(Path(row["path"]))  # raises on a damaged or altered file
    target = _active_file()
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=target.parent, delete=False) as stream:
        json.dump({"path": row["path"], "model": name, "chosen_at": datetime.now(UTC).isoformat()}, stream)
        temporary = Path(stream.name)
    os.replace(temporary, target)
    return row
