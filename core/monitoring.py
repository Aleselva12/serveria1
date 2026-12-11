"""Read-only host monitoring. No LLM, privileged commands or remote controls."""

import json
import os
import shutil
import subprocess
import threading
import time
from collections import deque
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen

import psutil
from fastapi import APIRouter

from core.infra.ollama_transport import get_ollama_base_url
from core.infra.ollama_transport import urlopen as ollama_urlopen
from programmer_agent.releases import request as updater_request
from updater.hardware_telemetry import cpu_temperature, gpu_metric

router = APIRouter(prefix="/api/v1", tags=["Home"])
_lock = threading.Lock()
_previous = None
_history = deque(maxlen=120)

def service_browser_url(identifier):
    """Public link from deployment configuration, separate from backend probes."""
    return os.getenv(f"CORA_SERVICE_{identifier.upper()}_BROWSER_URL", "").strip()


def now():
    return datetime.now(UTC).isoformat()


def hardware_metrics():
    if os.getenv("CORA_UPDATER_URL") and os.getenv("CORA_UPDATER_TOKEN"):
        try:
            metrics = updater_request("GET", "/host/telemetry", timeout=3)
            if (
                isinstance(metrics, dict)
                and "cpuTemperatureC" in metrics
                and isinstance(metrics.get("gpu"), dict)
            ):
                return metrics["cpuTemperatureC"], metrics["gpu"]
        except ValueError:
            pass
    return cpu_temperature(), gpu_metric()


def disks():
    result = []
    seen = set()
    for part in psutil.disk_partitions(all=False):
        if part.device in seen:
            continue
        try:
            usage = psutil.disk_usage(part.mountpoint)
        except OSError:
            continue
        seen.add(part.device)
        result.append(
            {
                "id": part.mountpoint,
                "label": part.mountpoint,
                "usedBytes": usage.used,
                "totalBytes": usage.total,
            }
        )
    if not result:
        root = Path.cwd().anchor
        usage = psutil.disk_usage(root)
        result.append(
            {
                "id": root,
                "label": root,
                "usedBytes": usage.used,
                "totalBytes": usage.total,
            }
        )
    return result


def power():
    try:
        battery = psutil.sensors_battery()
    except (AttributeError, OSError):
        battery = None
    if battery is None:
        return {
            "kind": "unknown",
            "detail": "Alimentazione e UPS non rilevabili dai sensori disponibili",
        }
    return {
        "kind": "mains" if battery.power_plugged else "battery",
        "detail": f"Batteria {battery.percent:.0f}%",
    }


@router.get("/server/telemetry")
def telemetry():
    global _previous
    temperature, gpu = hardware_metrics()
    with _lock:
        timestamp = now()
        clock = time.monotonic()
        counters = psutil.net_io_counters(pernic=True)
        stats = psutil.net_if_stats()
        interfaces = {
            name: item
            for name, item in counters.items()
            if name not in ("lo", "lo0") and name in stats and stats[name].isup
        }
        cpu = psutil.cpu_times()
        # Use deltas rather than cpu_percent's per-thread state in FastAPI's pool.
        cpu_total = sum(cpu) - getattr(cpu, "guest", 0) - getattr(cpu, "guest_nice", 0)
        cpu_idle = cpu.idle + getattr(cpu, "iowait", 0)
        percent = None
        network = None
        if _previous is not None:
            old_clock, old_total, old_idle, old_interfaces = _previous
            delta = cpu_total - old_total
            if delta > 0:
                percent = round(
                    max(0, min(100, 100 * (1 - (cpu_idle - old_idle) / delta))), 1
                )
                _history.append({"at": timestamp, "percent": percent})
            elapsed = clock - old_clock
            common = interfaces.keys() & old_interfaces.keys()
            if elapsed > 0 and common:
                network = {
                    "receiveBitsPerSecond": sum(
                        max(0, interfaces[n].bytes_recv - old_interfaces[n].bytes_recv)
                        for n in common
                    )
                    * 8
                    / elapsed,
                    "transmitBitsPerSecond": sum(
                        max(0, interfaces[n].bytes_sent - old_interfaces[n].bytes_sent)
                        for n in common
                    )
                    * 8
                    / elapsed,
                    "interfaceName": ", ".join(sorted(common)),
                }
        _previous = (clock, cpu_total, cpu_idle, interfaces)
        memory = psutil.virtual_memory()
        return {
            "sampledAt": timestamp,
            "cpu": {
                "percent": percent,
                "label": "CPU",
                "temperatureC": temperature,
                "detail": f"{psutil.cpu_count() or 0} processori logici",
            },
            "ram": {
                "percent": memory.percent,
                "label": "RAM",
                "detail": f"{(memory.total - memory.available) / 1024**3:.1f} / {memory.total / 1024**3:.1f} GiB",
            },
            "gpu": gpu,
            "disks": disks(),
            "network": network,
            "power": power(),
            "cpuHistory": list(_history),
        }


@router.get("/server/storage")
def storage():
    return {"sampledAt": now(), "disks": disks()}


@router.get("/system/status")
def service_status():
    timestamp = now()
    services = [
        {"id": "fastapi", "label": "FastAPI", "status": "ready", "checkedAt": timestamp},
        {"id": "cora", "label": "Cora", "status": "ready", "detail": "Interfaccia Cora sul server",
         "checkedAt": timestamp, "browserUrl": service_browser_url("cora")},
    ]
    targets = [
        (
            "ollama",
            "Ollama",
            get_ollama_base_url()
            + "/api/tags",
        )
    ]
    for identifier, label in [
        ("immich", "Immich"),
        ("magazzino_tele", "Magazzino Tele"),
        ("clienti", "Clienti"),
        ("preventivi", "Preventivi"),
        ("controllo_ordini", "Controllo Ordini"),
        ("n8n", "n8n"),
    ]:
        configured_url = os.getenv(f"CORA_SERVICE_{identifier.upper()}_URL", "").strip()
        public_url = service_browser_url(identifier)
        if identifier in ("controllo_ordini", "n8n") and not configured_url and not public_url:
            continue
        targets.append((identifier, label, configured_url))
    for identifier, label, url in targets:
        status, detail = "unknown", "Indirizzo di controllo non configurato"
        if url:
            try:
                with (ollama_urlopen if identifier == "ollama" else urlopen)(url, timeout=1) as response:
                    status = "ready" if 200 <= response.status < 400 else "error"
                detail = "Endpoint HTTP raggiungibile"
            except HTTPError as error:
                # The host answered HTTP: distinguish a failing endpoint from network loss.
                status, detail = "error", "Endpoint HTTP ha restituito " + str(error.code)
            except (OSError, ValueError):
                status, detail = "offline", "Endpoint HTTP non raggiungibile"
        services.append(
            {
                "id": identifier,
                "label": label,
                "status": status,
                "detail": detail,
                "checkedAt": timestamp,
                "browserUrl": service_browser_url(identifier),
            }
        )
    docker_status, docker_detail = (
        "unknown",
        "Docker CLI non disponibile per il backend",
    )
    containers = []
    if shutil.which("docker"):
        try:
            result = subprocess.run(
                ["docker", "ps", "-a", "--format", "{{json .}}"],
                capture_output=True,
                text=True,
                timeout=2,
                check=True,
            )
            containers = [
                json.loads(line) for line in result.stdout.splitlines() if line.strip()
            ]
            docker_status, docker_detail = "ready", "Docker daemon raggiungibile"
        except (OSError, ValueError, subprocess.SubprocessError):
            docker_status, docker_detail = (
                "unknown",
                "Docker non verificabile: accesso negato, daemon assente o timeout",
            )
    services.append(
        {
            "id": "docker",
            "label": "Docker",
            "status": docker_status,
            "detail": docker_detail,
            "checkedAt": timestamp,
        }
    )
    for container in containers:
        state = container.get("State", "")
        description = container.get("Status", "")
        status = (
            "error"
            if "unhealthy" in description
            else (
                "ready"
                if state == "running" and "health: starting" not in description
                else "offline" if state in ("exited", "dead") else "unknown"
            )
        )
        services.append(
            {
                "id": "docker:" + container.get("ID", ""),
                "label": container.get("Names", "Container"),
                "status": status,
                "detail": description,
                "checkedAt": timestamp,
            }
        )
    return {"checkedAt": timestamp, "services": services}
