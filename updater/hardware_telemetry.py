"""Fixed, read-only hardware measurements for the Debian host and local Cora."""

import math
import shutil
import subprocess
from pathlib import Path


def _read(path):
    try:
        return path.read_text().strip()
    except OSError:
        return ""


def _number(value):
    try:
        number = float(value)
        return number if math.isfinite(number) else None
    except ValueError:
        return None


def _temperature(path):
    value = _number(_read(path))
    return None if value is None else value / 1000


def cpu_temperature():
    preferred, fallback = [], []
    for sensor in Path("/sys/class/hwmon").glob("hwmon*"):
        if _read(sensor / "name") not in {"coretemp", "k10temp", "zenpower", "k8temp", "cpu_thermal"}:
            continue
        for path in sensor.glob("temp*_input"):
            value = _temperature(path)
            if value is None:
                continue
            label = _read(path.with_name(path.name.replace("_input", "_label"))).lower()
            readings = preferred if label.startswith("package id") or label == "tdie" else fallback
            readings.append(value)
    return max(preferred or fallback, default=None)


def _nvidia_metric():
    executable = shutil.which("nvidia-smi")
    if not executable:
        return None
    try:
        result = subprocess.run(
            [executable, "--query-gpu=name,utilization.gpu,temperature.gpu,memory.total,memory.free", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=2,
            check=True,
        )
    except (OSError, UnicodeError, subprocess.SubprocessError):
        return None
    devices = []
    for row in result.stdout.splitlines():
        fields = row.rsplit(",", 4)
        capacity = {}
        if len(fields) == 5:
            capacity = {"totalMiB": _number(fields[3]), "freeMiB": _number(fields[4])}
            fields = fields[:3]
        if len(fields) != 3:
            continue
        label, usage, temp = (field.strip() for field in fields)
        percent, temperature = _number(usage), _number(temp)
        if percent is not None and not 0 <= percent <= 100:
            percent = None
        if capacity or percent is not None or temperature is not None:
            devices.append({"label": label or "GPU NVIDIA", "percent": percent, "temperatureC": temperature, **capacity})
    if devices:
        return {**devices[0], "devices": devices} if "totalMiB" in devices[0] else devices[0]
    return None


def gpu_metric():
    metric = _nvidia_metric()
    if metric is not None:
        return metric
    for device in sorted(Path("/sys/class/drm").glob("card[0-9]*/device")):
        percent = _number(_read(device / "gpu_busy_percent"))
        if percent is not None:
            percent = max(0, min(100, percent))
        temperature = next(
            (
                value for sensor in sorted((device / "hwmon").glob("hwmon*"))
                if _read(sensor / "name") == "amdgpu"
                if (value := _temperature(sensor / "temp1_input")) is not None
            ),
            None,
        )
        if percent is not None or temperature is not None:
            return {"label": "GPU AMD", "percent": percent, "temperatureC": temperature}
    return {
        "label": "GPU",
        "percent": None,
        "temperatureC": None,
        "detail": "Nessun sensore GPU compatibile disponibile",
    }


def snapshot():
    return {"cpuTemperatureC": cpu_temperature(), "gpu": gpu_metric()}
