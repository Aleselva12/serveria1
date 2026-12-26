import unittest

from core import model_pair as pair
from core.model_checks import comparison, evidence

AT = "2026-01-01T10:00:00+00:00"


class ModelChecks(unittest.TestCase):
    def test_assignment(self):
        config = dict(role="research", model="m", machine_id="local", configuration_id="a")
        probe = dict(config, observed_at=AT, identity=True, reported_model="m", tool="pass", digest="hash")
        actual = dict(config, observed_at=AT, requested_model="m", reported_model="other", run_id="private")

        def result(c=config, digest="hash"):
            return evidence(c, digest, {"research": actual}, {"research": probe})

        self.assertEqual(result(), {"reply": {"at": AT, "matched": False}, "probe": {"at": AT, "tool": True}})
        self.assertNotIn("probe", result(digest="changed"))
        for key in ("role", "model", "machine_id", "configuration_id"):
            self.assertFalse(result({**config, key: "different"}))
        self.assertFalse(evidence(config, None, {"research": []}, {"research": 42}))

    def test_protocol(self):
        cpu = pair.requests(True)
        self.assertEqual(len(cpu), 5)
        for request in cpu:
            self.assertEqual(request["options"].pop("num_gpu"), 0)
        self.assertEqual(cpu, pair.requests(False))
        self.assertIn("tools", cpu[-1])

    def test_placement(self):
        row = dict(name=pair.MODEL, digest="d", context_length=4096, size_vram=1024)
        sample = dict(name="GPU", mib=1, busy=50)
        self.assertEqual(pair.check_backend(False, "d", [row], [sample])["peak_mib"], 1)
        for rows, samples in [
            ([row], []),
            ([row, row], [sample]),
            ([dict(row, digest="old")], [sample]),
            ([dict(row, context_length=512)], [sample]),
            ([row], [dict(sample, busy=0)]),
        ]:
            with self.assertRaises(ValueError):
                pair.check_backend(False, "d", rows, samples)
        with self.assertRaises(ValueError):
            pair.check_backend(True, "d", [dict(row, size_vram=0)], [sample])

    def test_historical_pair(self):
        local = [dict(name=pair.MODEL, digest="d")]
        cpu = dict(
            device="GPU",
            median_tps=12,
            median_seconds=2,
            peak_mib=0,
            busy_percent=0,
            allocated_bytes=0,
            tool="pass",
        )
        gpu = dict(cpu, peak_mib=10, busy_percent=12, allocated_bytes=100, tool="no_call")
        report = dict(
            model=pair.MODEL,
            digest="d",
            options=pair.OPTIONS,
            protocol=pair.protocol(),
            finished_at=AT,
            cpu=cpu,
            gpu=gpu,
        )
        self.assertFalse(comparison(report, local)["gpu"]["tool"])
        for bad in [
            dict(report, digest="new"),
            dict(report, protocol="old"),
            dict(report, cpu=None),
            dict(report, gpu=dict(gpu, median_tps=float("nan"))),
            dict(report, cpu=gpu),
        ]:
            self.assertIsNone(comparison(bad, local))
