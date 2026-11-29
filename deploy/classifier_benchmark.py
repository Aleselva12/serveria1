"""Collaudo del classificatore delle priorità su più modelli locali.

Uso, nel container API (dove Ollama è già configurato):

    docker compose exec api python -m deploy.classifier_benchmark \
        --models qwen3:0.6b,qwen3:1.7b --repeat 2 --out /state/classifier-benchmark.json

Esegue i casi di deploy/classifier_cases.json con lo stesso percorso della pagina
Roadmap (_evaluate), ma senza salvare valutazioni, senza scrivere nella mappa e senza
creare run in Attività. Le inferenze sono sequenziali: un modello alla volta.
I modelli devono essere già installati in Ollama; lo script non scarica nulla.
"""
from __future__ import annotations

import argparse
import json
import statistics
import time
from datetime import UTC, datetime
from pathlib import Path

CASES_PATH = Path(__file__).with_name("classifier_cases.json")
UNMOTIVATED_CHARS = 20


def load_cases(path: Path = CASES_PATH) -> list[dict]:
    from core.api.roadmap_classifier_api import PreviewRequest
    data = json.loads(path.read_text(encoding="utf-8"))
    cases = data["cases"]
    for case in cases:
        request = PreviewRequest(objectives=case["objectives"])
        ids = {item.id for item in request.objectives}
        expect = case.get("expect", {})
        referenced = [i for pair in expect.get("higher_than", []) for i in pair]
        referenced += [i for row in expect.get("close", []) for i in row[:2]]
        referenced += list(expect.get("low_confidence", []))
        unknown = set(referenced) - ids
        if unknown:
            raise ValueError(f"Caso {case['id']}: attese su ID inesistenti {sorted(unknown)}")
    return cases


def check_case(case: dict, ratings: list[dict]) -> dict:
    """Compare one evaluation with the case expectations. Pure function, no I/O."""
    by_id = {row["id"]: row for row in ratings}
    expect = case.get("expect", {})
    pairs = [(hi, lo, by_id[hi]["score"] > by_id[lo]["score"]) for hi, lo in expect.get("higher_than", [])]
    close = [(a, b, abs(by_id[a]["score"] - by_id[b]["score"]) <= int(limit))
             for a, b, limit in expect.get("close", [])]
    low = [(i, by_id[i]["confidence"] == "low") for i in expect.get("low_confidence", [])]
    unmotivated = sum(1 for row in ratings if len(row.get("explanation", "").strip()) < UNMOTIVATED_CHARS)
    return {
        "pairs_ok": sum(ok for *_, ok in pairs), "pairs_total": len(pairs),
        "close_ok": sum(ok for *_, ok in close), "close_total": len(close),
        "low_conf_ok": sum(ok for _, ok in low), "low_conf_total": len(low),
        "unmotivated": unmotivated, "ratings_total": len(ratings),
        "failed_expectations": [f"{hi}>{lo}" for hi, lo, ok in pairs if not ok]
        + [f"{a}≈{b}" for a, b, ok in close if not ok]
        + [f"{i} confidence low" for i, ok in low if not ok],
        "order": [row["id"] for row in ratings],
    }


def _ratio(ok: int, total: int) -> float | None:
    return round(ok / total, 3) if total else None


def summarize(model: str, runs: list[dict]) -> dict:
    valid = [run for run in runs if run["valid"]]
    latencies = sorted(run["latency_s"] for run in valid)
    def total(key):
        return sum(run["check"][key] for run in valid)
    orders: dict[str, list[list[str]]] = {}
    for run in valid:
        orders.setdefault(run["case"], []).append(run["check"]["order"])
    repeated = [o for o in orders.values() if len(o) > 1]
    stable = sum(1 for o in repeated if all(order == o[0] for order in o))
    return {
        "model": model,
        "runs": len(runs),
        "valid_rate": _ratio(len(valid), len(runs)),
        "latency_mean_s": round(statistics.mean(latencies), 2) if latencies else None,
        "latency_max_s": round(latencies[-1], 2) if latencies else None,
        "pair_agreement": _ratio(total("pairs_ok"), total("pairs_total")),
        "close_agreement": _ratio(total("close_ok"), total("close_total")),
        "admits_uncertainty": _ratio(total("low_conf_ok"), total("low_conf_total")),
        "unmotivated_rate": _ratio(total("unmotivated"), total("ratings_total")),
        "order_stability": _ratio(stable, len(repeated)),
        "errors": sorted({run["error"] for run in runs if run["error"]}),
    }


def run_benchmark(models: list[str], repeat: int = 1, cases: list[dict] | None = None,
                  evaluate=None, clock=time.perf_counter) -> dict:
    from core.api import roadmap_classifier_api as classifier
    cases = cases if cases is not None else load_cases()
    evaluate = evaluate or classifier._evaluate
    results = []
    for model in models:
        runs = []
        for attempt in range(repeat):
            for case in cases:
                request = classifier.PreviewRequest(objectives=case["objectives"])
                started = clock()
                entry = {"case": case["id"], "attempt": attempt + 1, "valid": False, "error": None}
                try:
                    output = evaluate(request, model=model)
                    entry["latency_s"] = round(clock() - started, 2)
                    entry["valid"] = True
                    entry["check"] = check_case(case, output["ratings"])
                except Exception as error:  # noqa: BLE001 - every failure is a measured outcome
                    entry["latency_s"] = round(clock() - started, 2)
                    entry["error"] = f"{type(error).__name__}: {getattr(error, 'detail', '') or error}"[:200]
                runs.append(entry)
                print(f"[{model}] {case['id']} #{attempt + 1}: "
                      + ("ok" if entry["valid"] else "errore") + f" in {entry['latency_s']} s", flush=True)
        results.append({"summary": summarize(model, runs), "runs": runs})
    return {"generated_at": datetime.now(UTC).isoformat(), "repeat": repeat,
            "cases": len(cases), "models": results,
            "note": "Misure locali indicative: attese proposte, non priorità deliberate."}


def render_table(report: dict) -> str:
    def fmt(value, pct=True):
        if value is None:
            return "–"
        return f"{value * 100:.0f}%" if pct else f"{value}"
    lines = ["| Modello | JSON valido | Latenza media | Latenza max | Ordini attesi | Duplicati vicini "
             "| Ammette incertezza | Non motivate | Ordine stabile |",
             "|---|---|---|---|---|---|---|---|---|"]
    for entry in report["models"]:
        s = entry["summary"]
        lines.append(f"| {s['model']} | {fmt(s['valid_rate'])} | {fmt(s['latency_mean_s'], False)} s "
                     f"| {fmt(s['latency_max_s'], False)} s | {fmt(s['pair_agreement'])} "
                     f"| {fmt(s['close_agreement'])} | {fmt(s['admits_uncertainty'])} "
                     f"| {fmt(s['unmotivated_rate'])} | {fmt(s['order_stability'])} |")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--models", default="qwen3:0.6b,qwen3:1.7b")
    parser.add_argument("--repeat", type=int, default=2, choices=range(1, 6))
    parser.add_argument("--out", default="")
    args = parser.parse_args(argv)
    models = [m.strip() for m in args.models.split(",") if m.strip()]
    report = run_benchmark(models, args.repeat)
    table = render_table(report)
    print("\n" + table)
    if args.out:
        Path(args.out).write_text(json.dumps({**report, "table": table}, ensure_ascii=False, indent=2),
                                  encoding="utf-8")
        print(f"\nReport salvato in {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
