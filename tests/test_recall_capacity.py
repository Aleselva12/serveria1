import os
import threading
import unittest
from collections import OrderedDict
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

from core import recall_capacity as capacity
from core.operation_samples import boundary, evidence
from core.server_samples import budget


class CapacityTests(unittest.TestCase):
    def setUp(self):
        self.config = dict(model="example", inference_machine="local", context_tokens=16384)
        self.model = dict(name="example:latest", placement="gpu", size=8*2**30, context=8192)
        self.data = dict(models=[self.model], ramPercent=20, ollama=True,
                         devices=[dict(label="P40", totalMiB=24576, freeMiB=16000)])
        self.key = capacity.signature(self.config, self.data)
        self.enterContext(patch.object(capacity, "_rates", OrderedDict()))
        self.enterContext(patch.dict(os.environ, CORA_PROMPT_TARGET_SECONDS="10"))

    def decide(self, prompt):
        return capacity.allowance(self.config, self.data, 16384, prompt, 1024)

    def test_cold_then_median_and_expiry(self):
        for rate in [200, 190]:
            capacity.observe(self.key, dict(prompt_eval_count=rate, prompt_eval_duration=10**9))
        self.assertEqual(self.decide(1500)["tokens"], 8192-1500-1024)
        capacity.observe(self.key, dict(prompt_eval_count=10000, prompt_eval_duration=10**9))
        self.assertEqual(self.decide(1500)["tokens"], 500)
        self.assertEqual(self.decide(2000)["tokens"], 0)
        with patch.dict(os.environ, CORA_PROMPT_TARGET_SECONDS="0"):
            self.assertEqual(self.decide(2000)["tokens"], 5168)
        with patch.object(capacity.time, "monotonic", return_value=10**12):
            self.assertIsNone(self.decide(2000)["promptTps"])
        self.data["devices"].append(dict(label="P40", totalMiB=24576, freeMiB=16000))
        self.assertIsNone(self.decide(2000)["promptTps"])

    def test_limits_and_isolation(self):
        for bad in ["-3", "nan", "inf", "wrong"]:
            with patch.dict(os.environ, CORA_PROMPT_TARGET_SECONDS=bad):
                self.assertEqual(capacity.target_seconds(), 15)
        self.assertEqual(self.decide(8100)["tokens"], 0)
        self.assertIsNone(capacity.signature({**self.config, "inference_machine":"remote"}, self.data))
        self.model["context"] = 16384
        light = budget(self.config, self.data)
        self.model["size"] = 40*2**30
        self.assertLess(budget(self.config, self.data)["chars"], light["chars"])
        self.assertNotEqual(capacity.signature(self.config, self.data), self.key)


class BoundaryTests(unittest.TestCase):
    def test_brief_operations_and_bound(self):
        run = SimpleNamespace(timings={}, lock=threading.RLock())
        with patch.dict(os.environ, CORA_OPERATION_SAMPLES="1"):
            boundary(run, "run", "running")
            boundary(run, "node", "running")
            for i in range(40):
                boundary(run, "tool", "running", i)
                boundary(run, "tool", "error", i)
        rows = run.timings["observations"]
        self.assertEqual(len(rows), 66)
        self.assertEqual(rows[0]["kind"], "run")
        self.assertEqual(rows[-1]["span"], "39")
        self.assertEqual(rows[-1]["status"], "error")
        self.assertTrue(run.timings["observations_partial"])
        with patch.dict(os.environ, CORA_OPERATION_SAMPLES="0"):
            boundary(run, "model", "completed")
        self.assertEqual(rows[-1]["span"], "39")

    def test_indicators_are_not_a_diagnosis(self):
        now = datetime.now(UTC)
        self.assertEqual(evidence([], [], now), {})
        rows = [dict(cpuMs=100, oomKills=7), dict(cpuMs=130, oomKills=8)]
        result = evidence(rows, [{"at":(now-timedelta(seconds=7)).isoformat()}], now)
        self.assertEqual(result, dict(cpuMs=30, oomKills=1, ageSeconds=7))

