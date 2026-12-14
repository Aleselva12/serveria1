"""One shared host sampler. Foreground requests only read an immutable cached snapshot."""
import json
import os
import threading
import time
from datetime import UTC, datetime

_latest = None
_stop = threading.Event()
_thread = None


def placement(model):
    total, gpu = model.get("size"), model.get("size_vram")
    if type(total) is not int or total <= 0 or type(gpu) is not int or gpu < 0:
        return "unknown"
    if not gpu:
        return "ram"
    return "gpu" if gpu >= total else "mixed"


def sample():
    import psutil

    from core.infra.ollama_transport import get_ollama_base_url, urlopen
    from core.monitoring import hardware_metrics

    temp, gpu = hardware_metrics()
    ram = psutil.virtual_memory()
    data = {"at": datetime.now(UTC).isoformat(), "ramPercent": ram.percent,
            "ramFreeMiB": ram.available // 2**20, "ramTotalMiB": ram.total // 2**20,
            "cpuPercent": psutil.cpu_percent(), "cpuC": temp,
            "networkUp": any(s.isup for name, s in psutil.net_if_stats().items() if name not in ("lo", "lo0")),
            "devices": gpu.get("devices", []) if gpu else [], "models": [], "ollama": False}
    try:
        with urlopen(get_ollama_base_url().rstrip("/") + "/api/ps", timeout=1) as response:
            rows = json.load(response)["models"]
        data["models"] = [{"name": str(m.get("name") or m.get("model"))[:160],
                           "placement": placement(m), "vram": m.get("size_vram"),
                           "size": m.get("size"), "context": m.get("context_length")} for m in rows[:32]]
        data["ollama"] = True
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        data["ollamaError"] = type(error).__name__
    return data


def latest():
    current = _latest
    if current and time.monotonic() - current[0] <= 30:
        return current[1]
    return None


def budget(config, data):
    """Expand only the retrieval slice of an already allocated model context."""
    base = {"items": 3, "chars": 1600, "reason": "baseline"}
    if not data or config.get("inference_machine") != "local" or not data.get("ollama"):
        return base
    model = next((m for m in data["models"] if m["name"].removesuffix(":latest") ==
                  str(config.get("model")).removesuffix(":latest")), None)
    if not model:
        return base
    window = model.get("context")
    if type(window) is not int or window <= 0:
        return base
    ctx = min(config.get("context_tokens") or 0, window)
    if data["ramPercent"] >= 90 or (ctx and ctx < 4096):
        return {"items": 1, "chars": 800, "reason": "pressure"}
    devices = data["devices"]
    if (model["placement"] != "gpu" or ctx < 8192 or not devices
            or any(not isinstance(d.get("freeMiB"), (int, float)) or not isinstance(d.get("totalMiB"), (int, float))
                   or not 0 <= d["freeMiB"] <= d["totalMiB"] for d in devices)):
        return base
    free = sum(d["freeMiB"] for d in devices)
    if all((d.get("percent") or 0) >= 95 for d in devices):
        return base
    if free < 1024:
        return {"items": 2, "chars": 1100, "reason": "low_vram"}
    # Free device memory is a capacity signal, not space allocated to the KV cache.
    size = model.get("size")
    footprint = size / 2**20 if type(size) is int and size > 0 else 0
    units = min(4, free / (8192 + footprint / 4), (ctx - 4096) / 3072)
    if units > 0:
        return {"items": 3 + int(units), "chars": 1600 + int(550 * units),
                "reason": "gpu", "freeMiB": int(free), "modelMiB": int(footprint) or None}
    return base


def current_budget():
    from core.runtime import current_run
    run = current_run.get()
    if not run or os.getenv("CORA_ADAPTIVE_MEMORY", "1") == "0":
        return budget({}, None)
    if "memory_budget" not in run.timings:
        run.timings["memory_budget"] = budget(run.timings.get("configuration", {}), latest())
    return run.timings["memory_budget"]


def _loop():
    global _latest
    from psycopg.types.json import Jsonb

    from core.infra.database import db_connection
    from core.infra.logging import report_swallowed_error
    from core.monitoring import service_status

    services = {}
    refresh = 0
    while not _stop.is_set():
        try:
            if time.monotonic() >= refresh:
                refresh = time.monotonic() + 60
                result = service_status()
                services = {"checked": result["checkedAt"], "services": [
                    {k: item.get(k) for k in ("label", "status")} for item in result["services"][:50]]}
            data = {**sample(), **services}
            _latest = (time.monotonic(), data)
            if _stop.is_set():
                break
            with db_connection() as conn:
                conn.execute("INSERT INTO server_samples VALUES (%s,%s) ON CONFLICT DO NOTHING",
                             (data["at"], Jsonb(data)))
                conn.execute("DELETE FROM server_samples WHERE sampled_at < now()-interval '7 days'")
                conn.execute("DELETE FROM visible_model_output WHERE saved_at < now()-interval '7 days'")
        except Exception as error:
            report_swallowed_error("server_samples", error, component="server_samples")
        _stop.wait(10)


def start():
    global _thread
    if _thread and _thread.is_alive():
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, daemon=True, name="cora-server-samples")
    _thread.start()


def stop():
    _stop.set()
    if _thread:
        _thread.join(timeout=3)

