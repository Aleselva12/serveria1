"""Live inbox delivery across a process crash. No external transports or real users."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID, uuid4

from core.api import inbox_api
from core.domain import automation_drafts as drafts
from core.domain import automation_runs as runs
from core.infra.database import close_pool, db_connection
from tests.test_automation_runs import BINDINGS, graph, ok


@unittest.skipUnless(
    os.getenv("CORA_RUNTIME_TEST_DATABASE_URL")
    and os.getenv("CORA_RUNTIME_TEST_DATABASE_URL") == os.getenv("CORA_DATABASE_URL"),
    "Requires disposable PostgreSQL",
)
class LiveAutomation(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(
            patch.dict(
                os.environ,
                CORA_AUTOMATION_ROOT=str(root / "drafts"),
                CORA_AUTOMATION_RUNS_ROOT=str(root / "runs"),
            )
        )
        self.addCleanup(close_pool)

    def test_crash_after_delivery_before_checkpoint(self):
        draft = drafts.save_draft(
            dict(
                title="Live inbox",
                nodes=[
                    dict(id="start", kind="trigger", label="Start", x=1, y=1, config={"recover": True}),
                    dict(
                        id="end", kind="output", label="Receipt", x=250, y=1, config={"destination": "inbox"}
                    ),
                ],
                edges=[dict(id="link", source="start", target="end")],
            )
        )
        run = runs.create_run(draft["id"], 1, "live", {}, {})
        # Stop the child after the notification has committed, before the node is saved.
        child = """
import os, sys
from core.domain import automation_runs as runs, automation_reminders as reminders
schedule = reminders.schedule
def crash(*args, **kwargs):
    schedule(*args, **kwargs)
    os._exit(73)
reminders.schedule = crash
runs.process(runs.get_run(sys.argv[1]))
"""
        result = subprocess.run([sys.executable, "-c", child, run["id"]], timeout=45, check=False)
        self.assertEqual(result.returncode, 73)

        def receipts():
            with db_connection() as conn:
                return conn.execute(
                    "SELECT id,dismissed_at FROM app_notifications WHERE ref=%s", (run["id"],)
                ).fetchall()

        before = receipts()
        self.assertEqual(len(before), 1)
        self.assertIsNone(before[0]["dismissed_at"])
        runs.recover_interrupted()
        resumed = runs.process(runs.get_run(run["id"]))
        self.assertEqual(resumed["status"], "succeeded")
        self.assertEqual(resumed["recoveries"], 1)
        self.assertEqual(receipts(), before)
        identifier = UUID(resumed["nodes"]["end"]["notification_id"])
        self.assertEqual(identifier, before[0]["id"])
        self.assertTrue(inbox_api.mark_seen(identifier)["seen"])
        seen = receipts()
        self.assertIsNotNone(seen[0]["dismissed_at"])
        runs.recover_interrupted()
        inbox_api.mark_seen(identifier)
        self.assertEqual(receipts(), seen)

    def test_cancel_during_tool_rejects_late_request(self):
        draft = drafts.save_draft(graph())
        run = runs.create_run(draft["id"], 1, "live", {"topic": "sample"}, BINDINGS)
        identifier = uuid4()

        def execute(capability, payload):
            if capability == "search:cap":
                return ok({"count": 1, "items": ["example"]})
            runs.cancel_run(run["id"])
            with db_connection() as conn:
                conn.execute(
                    """INSERT INTO action_approvals (id,actor,action,tool_id,payload)
                             VALUES (%s,'automation','send','email.send','{}'::jsonb)""",
                    (identifier,),
                )
            return SimpleNamespace(
                status="pending", value=None, operation_id="op", approval_id=str(identifier), error=None
            )

        result = runs.process(run, execute=execute)
        self.assertEqual(result["status"], "cancelled")
        self.assertEqual(runs.get_run(run["id"])["nodes"]["send"]["status"], "cancelled")
        self.assertEqual(runs.approval_decision(str(identifier))["status"], "rejected")
