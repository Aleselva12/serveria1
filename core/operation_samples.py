"""Lightweight boundary observations. Never probe external services on a request."""
import os
import time
from datetime import UTC, datetime
from pathlib import Path


def boundary(run, kind, status, span=None):
    if os.getenv("CORA_OPERATION_SAMPLES", "1") == "0" or kind not in {"model", "tool", "run"}:
        return
    try:
        import psutil

        row = dict(at=datetime.now(UTC).isoformat(), kind=kind, status=status,
                   span=str(span) if span else None, cpuMs=round(time.process_time()*1000, 1))
        try:
            row["rssMiB"] = round(psutil.Process().memory_info().rss / 2**20, 1)
            row["ramFreeMiB"] = psutil.virtual_memory().available // 2**20
        except (OSError, psutil.Error):
            pass
        try:
            events = dict(line.split() for line in Path("/sys/fs/cgroup/memory.events").read_text().splitlines())
            row["oomKills"] = int(events["oom_kill"])
        except (OSError, KeyError, ValueError):
            pass
        with run.lock:
            rows = run.timings.setdefault("observations", [])
            rows.append(row)
            if len(rows) > 66:
                del rows[1]
                run.timings["observations_partial"] = True
    except Exception:
        # Even missing process permissions must leave run transitions intact.
        return


def evidence(rows, history, finished):
    result = {}
    if len(rows) >= 2:
        first, last = rows[0], rows[-1]
        for field in ("cpuMs", "rssMiB", "oomKills"):
            if field in first and field in last:
                result[field] = round(last[field] - first[field], 1)
    if finished and history:
        stamp = datetime.fromisoformat(history[0]["at"])
        result["ageSeconds"] = round((finished - stamp).total_seconds(), 1)
    return result
