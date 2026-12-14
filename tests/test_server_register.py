import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from core.server_samples import budget, placement
from updater import hardware_telemetry


class HardwareTests(unittest.TestCase):
    def test_inventory(self):
        output = "P40, 4, 51, 24576, 10000\nP40, 35, 38, 24576, 20000"
        with patch.object(hardware_telemetry.shutil, "which", return_value="nvidia-smi"), \
                patch.object(hardware_telemetry.subprocess, "run", return_value=SimpleNamespace(stdout=output)):
            devices = hardware_telemetry.gpu_metric()["devices"]
            self.assertEqual([d["freeMiB"] for d in devices], [10000, 20000])

    def test_placement(self):
        for size, vram, expected in [(10, 0, "ram"), (10, 6, "mixed"), (10, 10, "gpu"), (10, None, "unknown")]:
            self.assertEqual(placement({"size": size, "size_vram": vram}), expected)

    def test_scaling(self):
        config = {"inference_machine":"local", "context_tokens":16384, "model":"test"}
        model = {"name":"test:latest", "placement":"gpu", "context":16384}
        data = {"ramPercent":40, "ollama":True, "models":[model], "devices":[]}
        for free, count, items in [(12000,1,4),(12000,2,5),(12000,3,7),(200,3,2),(None,2,3)]:
            data["devices"] = [{"totalMiB":24576, "freeMiB":free}]*count
            self.assertEqual(budget(config, data)["items"], items)
        data["devices"] = [{"totalMiB":24576, "freeMiB":22000}]*3
        for changes in ({"inference_machine":"desktop"},{"context_tokens":4096},{"model":"other"}):
            self.assertEqual(budget({**config,**changes}, data)["items"],3)
        for changes in ({"ramPercent":95},{"ollama":False},{"models":[]},{"models":[{**model,"placement":"mixed"}]}):
            self.assertLessEqual(budget(config, {**data,**changes})["items"],3)
        self.assertEqual(budget(config, None)["items"],3)


@unittest.skipUnless(os.getenv("CORA_RUNTIME_TEST_DATABASE_URL"), "Disposable PostgreSQL")
class ArchiveTests(unittest.TestCase):
    def test_owner_projection_and_cleanup(self):
        from core.api.server_register import server_run
        from core.infra import database
        from core.runtime import Runtime, publish_thinking

        self.assertEqual(database.DATABASE_URL, os.environ["CORA_RUNTIME_TEST_DATABASE_URL"])
        cid = uuid4()
        with database.db_connection() as conn:
            conn.execute("INSERT INTO conversations (id) VALUES (%s)", (cid,))
        runtime = Runtime()
        def execute(run):
            publish_thinking(run, "supervisor", "first", "Prova visibile")
            publish_thinking(run, "supervisor", "second", "Secondo testo")
            raise ValueError("private")
        run = runtime.submit(str(cid), execute)
        try:
            self.assertTrue(run.done.wait(10))
            data = server_run(run.id)
            self.assertEqual(data["error"],"ValueError")
            self.assertEqual([x["status"] for x in data["observations"]], ["running", "failed"])
            self.assertIn("cpuMs", data["evidence"])
            self.assertEqual([s["text"] for s in data["visible"]],["Prova visibile","Secondo testo"])
            self.assertNotIn("Prova visibile",str(run.timings))
            with database.db_connection() as conn:
                conn.execute("DELETE FROM conversations WHERE id=%s",(cid,))
            self.assertFalse(server_run(run.id)["visible"])
        finally:
            runtime.shutdown()
            with database.db_connection() as conn:
                conn.execute("DELETE FROM conversations WHERE id=%s",(cid,))
                conn.execute("DELETE FROM domain_events WHERE root_run_id=%s",(run.id,))
                conn.execute("DELETE FROM runtime_runs WHERE id=%s",(run.id,))
