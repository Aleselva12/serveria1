import unittest
from unittest.mock import patch

from deploy import classifier_benchmark as bench


def _ratings(case, scores=None, confidence="medium", explanation="Motivazione sufficiente e breve."):
    scores = scores or {}
    rows = [{"id": o["id"], "score": scores.get(o["id"], 50), "confidence": confidence,
             "explanation": explanation} for o in case["objectives"]]
    return sorted(rows, key=lambda r: (-r["score"], r["id"]))


class ClassifierBenchmarkTests(unittest.TestCase):
    def setUp(self):
        self.cases = bench.load_cases()

    def test_cases_are_valid_requests_with_known_ids(self):
        self.assertGreaterEqual(len(self.cases), 10)
        self.assertEqual(len({c["id"] for c in self.cases}), len(self.cases))
        kinds = set()
        for case in self.cases:
            kinds |= set(case["expect"])
        self.assertEqual(kinds, {"higher_than", "close", "low_confidence"})

    def test_unknown_expectation_id_is_rejected(self):
        import json
        import tempfile
        from pathlib import Path
        bad = {"cases": [{"id": "x", "objectives": [{"id": "A1", "title": "Titolo valido"}],
                          "expect": {"higher_than": [["A1", "ZZ"]]}}]}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cases.json"
            path.write_text(json.dumps(bad), encoding="utf-8")
            with self.assertRaises(ValueError):
                bench.load_cases(path)

    def test_check_case_counts_pairs_close_and_uncertainty(self):
        case = {"objectives": [{"id": "A"}, {"id": "B"}, {"id": "C"}],
                "expect": {"higher_than": [["A", "B"], ["C", "A"]], "close": [["A", "B", 10]],
                           "low_confidence": ["C"]}}
        result = bench.check_case(case, _ratings(case, {"A": 70, "B": 65, "C": 40}, explanation="ok"))
        self.assertEqual((result["pairs_ok"], result["pairs_total"]), (1, 2))
        self.assertEqual((result["close_ok"], result["close_total"]), (1, 1))
        self.assertEqual((result["low_conf_ok"], result["low_conf_total"]), (0, 1))
        self.assertEqual(result["unmotivated"], 3)
        self.assertIn("C>A", result["failed_expectations"])

    def test_benchmark_measures_validity_latency_and_stability_without_writes(self):
        cases = self.cases[:3]
        calls = []

        def evaluate(request, model):
            calls.append(model)
            case = next(c for c in cases if [o["id"] for o in c["objectives"]] ==
                        [o.id for o in request.objectives])
            if model == "broken":
                raise ValueError("JSON non valido")
            winners = {pair[0]: 90 for pair in case["expect"].get("higher_than", [])}
            return {"ratings": _ratings(case, winners)}

        ticks = iter(range(1000))
        with patch("core.domain.priority_evaluations.save") as save:
            report = bench.run_benchmark(["good", "broken"], repeat=2, cases=cases,
                                         evaluate=evaluate, clock=lambda: next(ticks))
        save.assert_not_called()
        self.assertEqual(calls.count("good"), 6)
        good, broken = (m["summary"] for m in report["models"])
        self.assertEqual(good["valid_rate"], 1.0)
        self.assertEqual(good["pair_agreement"], 1.0)
        self.assertEqual(good["order_stability"], 1.0)
        self.assertEqual(broken["valid_rate"], 0.0)
        self.assertIsNone(broken["pair_agreement"])
        self.assertTrue(broken["errors"])
        table = bench.render_table(report)
        self.assertIn("| good | 100%", table)
        self.assertIn("| broken | 0%", table)

    def test_evaluate_accepts_model_override(self):
        from core.api import roadmap_classifier_api as classifier
        with patch.object(classifier, "model_status", return_value={
                "available": True, "installed": True}) as status, \
                patch.object(classifier, "urlopen", side_effect=TimeoutError):
            with self.assertRaises(classifier.HTTPException):
                classifier._evaluate(classifier.PreviewRequest(
                    objectives=[{"id": "A1", "title": "Titolo valido"}]), model="qwen3:0.6b")
        status.assert_called_once_with("qwen3:0.6b")


if __name__ == "__main__":
    unittest.main()
