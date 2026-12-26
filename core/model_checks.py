"""Read historical probes without turning them into live routing decisions."""

import json
import math
from datetime import datetime

from core.model_evidence import _path, matches_requested


def read(name):
    try:
        data = json.loads(_path().with_name(name).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (ValueError, OSError, RecursionError):
        return {}


def date(value):
    try:
        return datetime.fromisoformat(value).isoformat()
    except (TypeError, ValueError):
        return None


def evidence(config, digest, observed, probes):
    role = config.get("role")
    result = {}

    def same(row):
        return (
            isinstance(row, dict)
            and all(
                config.get(k) and row.get(k) == config[k] for k in ("role", "machine_id", "configuration_id")
            )
            and date(row.get("observed_at"))
        )

    actual = observed.get(role)
    if (
        same(actual)
        and actual.get("requested_model") == config["model"]
        and isinstance(actual.get("reported_model"), str)
        and actual["reported_model"]
    ):
        result["reply"] = dict(
            at=date(actual["observed_at"]),
            matched=matches_requested(config["model"], actual["reported_model"]),
        )
    probe = probes.get(role)
    if (
        same(probe)
        and config["machine_id"] == "local"
        and digest
        and digest == probe.get("digest")
        and config["model"] == probe.get("model")
        and probe.get("identity") is True
        and probe.get("reported_model") == config["model"]
    ):
        result["probe"] = dict(at=date(probe["observed_at"]), tool=probe.get("tool") == "pass")
    return result


def comparison(report, local):
    from core.model_pair import MODEL, OPTIONS, protocol

    if not (
        report.get("model") == MODEL
        and report.get("options") == OPTIONS
        and report.get("protocol") == protocol()
        and date(report.get("finished_at"))
        and any(
            m.get("name") == MODEL and m.get("digest") and m["digest"] == report.get("digest") for m in local
        )
    ):
        return None
    result = dict(model=MODEL, at=date(report["finished_at"]), context=OPTIONS["num_ctx"])
    for key in ("cpu", "gpu"):
        row = report.get(key)
        if not isinstance(row, dict) or not isinstance(row.get("device"), str) or not row["device"]:
            return None
        for field in ("median_tps", "median_seconds", "peak_mib", "busy_percent", "allocated_bytes"):
            value = row.get(field)
            if type(value) not in (int, float) or not 0 <= value < 1e18 or not math.isfinite(value):
                return None
            if (value > 0) != (key == "gpu" or field.startswith("median")):
                return None
        if row["busy_percent"] > 100 or not isinstance(row.get("tool"), str):
            return None
        result[key] = dict(
            tps=row["median_tps"],
            seconds=row["median_seconds"],
            mib=row["peak_mib"],
            tool=row["tool"] == "pass",
        )
    if report["gpu"]["device"] != report["cpu"]["device"]:
        return None
    result["device"] = report["gpu"]["device"]
    return result
