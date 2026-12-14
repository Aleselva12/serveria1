"""Bound optional evidence by headroom and observed prompt processing speed."""
import math
import os
import statistics
import threading
import time
from collections import OrderedDict, deque

_rates = OrderedDict()
_lock = threading.Lock()


def target_seconds():
    try:
        value = float(os.getenv("CORA_PROMPT_TARGET_SECONDS", "15"))
        return value if math.isfinite(value) and 0 <= value <= 3600 else 15
    except ValueError:
        return 15


def signature(config, data):
    if not data or not data.get("ollama") or config.get("inference_machine") != "local":
        return None
    name = str(config.get("model")).removesuffix(":latest")
    model = next((m for m in data["models"] if m["name"].removesuffix(":latest") == name), None)
    if not model or model["placement"] == "unknown":
        return None
    return (name, model["placement"], model.get("context"), model.get("size"),
            tuple((d.get("label"), d.get("totalMiB")) for d in data["devices"]))


def observe(key, usage):
    count, ns = usage.get("prompt_eval_count"), usage.get("prompt_eval_duration")
    if not key or not count or count < 64 or not ns or ns < 1_000_000:
        return
    rate = count * 1e9 / ns
    if not 0 < rate <= 100000:
        return
    with _lock:
        _rates.setdefault(key, deque(maxlen=9)).append((time.monotonic(), rate))
        _rates.move_to_end(key)
        if len(_rates) > 32:
            _rates.popitem(last=False)


def allowance(config, data, window, prompt, output):
    """Prompt includes tools and retained history. Reserve generation separately."""
    key = signature(config, data)
    if key and type(key[2]) is int and key[2] > 0:
        window = min(window, key[2])
    with _lock:
        rates = [rate for stamp, rate in _rates.get(key, ()) if time.monotonic()-stamp < 1800]
    speed = statistics.median(rates) if len(rates) >= 3 else None
    seconds = target_seconds()
    space = max(0, window - output - prompt)
    tokens = space
    if speed and seconds:
        tokens = min(space, max(0, int(seconds * speed) - prompt))
    return dict(window=window, prompt=prompt, output=output, space=space, tokens=tokens,
                promptTps=round(speed, 1) if speed else None, samples=len(rates),
                target=seconds, constraint="time" if tokens < space else "window")

