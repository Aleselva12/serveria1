"""Operator-only CPU and GPU comparison. Run with python -m core.model_pair on an idle server."""

import hashlib
import json
import os
import statistics
import tempfile
import threading
import time
from datetime import UTC, datetime

from core.model_garage import idle, models, ollama
from core.model_trials import TOOL, _chat, _metrics, tool_verdict
from core.models import RUNTIME_SETTINGS_PATH
from core.native_gpu import rpc

MODEL = "qwen3.5:4b"
OPTIONS = {"num_ctx": 4096, "temperature": 0, "seed": 42, "num_predict": 160}
PROMPTS = [
    "Rispondi solo OK.",
    "Descrivi in tre frasi lo scopo di un preventivo.",
    "Descrivi in tre frasi lo scopo di un inventario.",
    "Descrivi in tre frasi lo scopo di un calendario.",
    "Elenca i documenti nella cartella clienti della Libreria.",
]


def requests(cpu):
    return [
        dict(
            model=MODEL,
            keep_alive="8s",
            think=False,
            options={**OPTIONS, **({"num_gpu": 0} if cpu else {})},
            messages=[dict(role="user", content=text)],
            **({"tools": [TOOL]} if i == 4 else {}),
        )
        for i, text in enumerate(PROMPTS)
    ]


def check_backend(cpu, digest, rows, samples):
    if len(rows) != 1 or not samples:
        raise ValueError("Misurazione non isolata")
    row = rows[0]
    if row["name"] != MODEL or row["digest"] != digest or row["context_length"] != OPTIONS["num_ctx"]:
        raise ValueError("Modello o contesto diverso")
    peak = max(s["mib"] for s in samples)
    busy = max(s["busy"] for s in samples)
    devices = {s["name"] for s in samples}
    if (
        len(devices) != 1
        or (cpu and (row["size_vram"] != 0 or peak or busy))
        or (not cpu and (row["size_vram"] <= 0 or not peak or not busy))
    ):
        raise ValueError("Posizionamento non verificato")
    return dict(device=devices.pop(), peak_mib=peak, busy_percent=busy, allocated_bytes=row["size_vram"])


def measure(cpu, digest):
    if not idle() or ollama("ps")["models"] or rpc("gpu_sample")["mib"]:
        raise ValueError("Attendere che modelli e GPU siano liberi")
    samples = []
    stop = threading.Event()

    failed = threading.Event()

    def monitor():
        try:
            while not stop.is_set():
                samples.append(rpc("gpu_sample"))
                stop.wait(0.35)
        except Exception:
            failed.set()

    thread = threading.Thread(target=monitor, daemon=True)
    thread.start()
    timings = []
    try:
        for i, payload in enumerate(requests(cpu)):
            if not idle():
                raise ValueError("Server occupato")
            start = time.monotonic()
            reply = _chat("local", payload)
            elapsed = round(time.monotonic() - start, 3)
            if reply.get("model") != MODEL or not reply.get("done") or reply.get("done_reason") == "length":
                raise ValueError("Risposta assente, diversa o troncata")
            rows = ollama("ps")["models"]
            if (
                len(rows) != 1
                or rows[0]["context_length"] != OPTIONS["num_ctx"]
                or rows[0]["digest"] != digest
                or (rows[0]["size_vram"] == 0) != cpu
            ):
                raise ValueError("Cambio di modello o dispositivo")
            if i < 4 and not reply["message"]["content"].strip():
                raise ValueError("Risposta vuota")
            timings.append(dict(seconds=elapsed, tokens=reply.get("eval_count"), **_metrics(reply)))
    finally:
        stop.set()
        thread.join(12)
    if failed.is_set() or thread.is_alive() or not samples:
        raise ValueError("Telemetria assente")
    hardware = check_backend(cpu, digest, rows, samples)
    warm = timings[1:4]
    return dict(
        **hardware,
        timings=timings,
        tool=tool_verdict(reply["message"]),
        median_tps=statistics.median(m["generation_tps"] for m in warm),
        median_seconds=statistics.median(m["seconds"] for m in warm),
    )


def protocol():
    return hashlib.sha256(json.dumps(requests(False), sort_keys=True).encode()).hexdigest()


def main():
    digest = models()[MODEL]["digest"]
    profile = protocol()
    version = ollama("version")["version"]
    report = dict(
        model=MODEL,
        digest=digest,
        protocol=profile,
        options=OPTIONS,
        version=version,
        started_at=datetime.now(UTC).isoformat(),
    )
    report["cpu"] = measure(True, digest)
    print("CPU", report["cpu"], flush=True)
    for _ in range(25):
        if not ollama("ps")["models"] and not rpc("gpu_sample")["mib"]:
            break
        time.sleep(1)
    report["gpu"] = measure(False, digest)
    print("GPU", report["gpu"], flush=True)
    if (
        models()[MODEL]["digest"] != digest
        or ollama("version")["version"] != version
        or report["cpu"]["device"] != report["gpu"]["device"]
    ):
        raise ValueError("Configurazione cambiata")
    report["finished_at"] = datetime.now(UTC).isoformat()
    path = RUNTIME_SETTINGS_PATH.parent / "model-pair.json"
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as out:
        json.dump(report, out)
        out.flush()
        os.fsync(out.fileno())
    os.replace(out.name, path)


if __name__ == "__main__":
    main()
