import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.api.read_plan_api import router
from core.domain import read_plan as p


class ReadPlanTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        lib = root / "library"
        lib.mkdir()
        self.doc = lib / "example.txt"
        self.text = "Consegna ad aprile. Quantità prevista 45 unità."
        self.doc.write_text(self.text, encoding="utf-8")
        self.enterContext(
            patch.dict(
                os.environ,
                CORA_RUNTIME_MODE="server",
                CORA_KNOWLEDGE_ROOT=str(lib),
                CORA_LIBRARY_ORIGINALS_ROOT=str(root / "originals"),
            )
        )
        self.enterContext(patch.object(p, "FILE", root / "private" / "plan.json"))
        self.enterContext(patch("core.permissions.policy_overrides", return_value={}))
        app = FastAPI()
        app.include_router(router)
        self.client = self.enterContext(TestClient(app))
        self.url = "/api/v1/runtime/read-plan"
        self.goal = dict(objective="Quando?", path="example.txt")

    def test_resume_only_remaining_step(self):
        self.assertEqual(self.client.post(self.url, json=self.goal).status_code, 202)
        with patch.object(p, "infer", return_value=({"ids": [1]}, "reader")) as model:
            p.advance()
            self.assertEqual(model.call_args.args[0], "research")
        self.assertNotIn(self.text, p.FILE.read_text())
        self.assertEqual(p.load()["phase"], "structure")
        with patch.object(p, "infer", return_value=({"draft": "Ad aprile.", "ids": [1]}, "writer")) as model:
            p.advance()
            p.advance()
            model.assert_called_once()
            self.assertEqual(model.call_args.args[0], "structure")
            self.assertNotIn("45", str(model.call_args.args[2]))
        data = self.client.get(self.url).json()
        self.assertEqual(data["agents"], dict(research="reader", structure="writer"))
        self.assertEqual(data["sources"], [dict(number=1, text="Consegna ad aprile.")])
        self.assertEqual(self.doc.read_text(encoding="utf-8"), self.text)
        self.doc.write_text("changed")
        self.assertNotIn("draft", p.status())

    def test_no_arbitrary_actions_or_paths(self):
        for path in ("../example.txt", ".hidden.md", "photo.png", "example.py", "/tmp/file.txt"):
            self.assertEqual(self.client.post(self.url, json=dict(self.goal, path=path)).status_code, 409)
        self.assertEqual(self.client.post(self.url, json=dict(self.goal, actions=["send"])).status_code, 422)
        self.assertIsNone(p.load())

    def test_recheck_source_and_permissions(self):
        p.create(**self.goal)
        with patch.object(p, "infer", return_value=({"ids": [1]}, "reader")):
            p.advance()
        self.doc.write_text("replaced")
        with patch.object(p, "infer") as model:
            p.advance()
            self.assertIn("error", p.load())
            self.doc.write_text(self.text, encoding="utf-8")
            p.control(p.load()["id"], "retry")
            with patch.object(p, "require_permission", side_effect=PermissionError):
                p.advance()
                self.assertEqual(p.status()["phase"], "blocked")
            model.assert_not_called()

    def test_invalid_evidence_and_cancellation(self):
        p.create(**self.goal)
        with patch.object(p, "infer", return_value=({"ids": [999]}, "reader")):
            p.advance()
        self.assertIn("error", p.load())
        key = p.load()["id"]
        p.control(key, "retry")

        def cancel(*args):
            p.control(key, "clear")
            return {"ids": [1]}, "reader"

        with patch.object(p, "infer", side_effect=cancel):
            p.advance()
        self.assertIsNone(p.load())

    def test_crash_retries_are_bounded(self):
        p.create(**self.goal)
        with patch.object(p, "infer", side_effect=SystemExit) as model:
            for _ in range(2):
                with self.assertRaises(SystemExit):
                    p.advance()
            p.advance()
            self.assertEqual(model.call_count, 2)
            self.assertIn("error", p.load())

    def test_reject_remote_and_tool_calls(self):
        with patch.object(p, "resolve_model", return_value=dict(machine_id="worker", model="model")):
            with self.assertRaises(PermissionError):
                p.infer("research", "test", {})
        with (
            patch.object(p, "resolve_model", return_value=dict(machine_id="local", model="model")),
            patch(
                "core.model_trials._chat", return_value={"message": {"tool_calls": [{"name": "send"}]}}
            ) as chat,
        ):
            with self.assertRaises(ValueError):
                p.infer("structure", "test", {})
            self.assertNotIn("tools", chat.call_args.args[1])
