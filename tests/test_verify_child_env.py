"""Nightly regression suites must not inherit the live server environment."""
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from core.domain import google_calendar
from deploy import verify_nodes as verifier

LIVE = {"PATH": "/usr/bin", "HOME": "/root", "LC_ALL": "C.UTF-8", "PYTHONUNBUFFERED": "1",
        "CORA_DATABASE_URL": "postgresql://real", "POSTGRES_PASSWORD": "x", "CORA_MODEL": "qwen3:8b",
        "CORA_GOOGLE_CALENDAR_TOKEN_PATH": "/state/token.json", "CORA_VERIFICATION_SYNTHETIC": "0"}


class ChildEnvTests(unittest.TestCase):
    def test_regression_children_get_only_a_clean_environment(self):
        action = next(iter(verifier.REGRESSIONS))
        with patch.dict(os.environ, LIVE, clear=True):
            env = verifier._child_env(action, {"CORA_EXTRA": "1"})
        self.assertEqual(env, {"PATH": "/usr/bin", "HOME": "/root", "LC_ALL": "C.UTF-8", "PYTHONUNBUFFERED": "1",
                               "CORA_EMBEDDING_MODEL": "", "CORA_VERIFICATION_SYNTHETIC": "1"})

    def test_every_tree_regression_suite_is_scrubbed(self):
        with patch.dict(os.environ, LIVE, clear=True):
            for action in verifier.REGRESSIONS:
                self.assertNotIn("CORA_DATABASE_URL", verifier._child_env(action), action)

    def test_live_checks_keep_the_server_environment(self):
        with patch.dict(os.environ, LIVE, clear=True):
            env = verifier._child_env("memory_write", {"CORA_EXTRA": "1"})
        self.assertEqual(env["CORA_DATABASE_URL"], "postgresql://real")
        self.assertEqual(env["CORA_EXTRA"], "1")
        self.assertEqual(env["CORA_VERIFICATION_SYNTHETIC"], "0")

    def test_calendar_regression_passes_when_persisted_oauth_token_is_visible(self):
        with TemporaryDirectory() as folder:
            token = Path(folder) / "token.json"
            token.write_text("{}", encoding="utf-8")
            with (
                patch.dict(os.environ, {"CORA_VERIFICATION_SYNTHETIC": "1"}, clear=True),
                patch.object(google_calendar, "TOKEN_PATH", token),
                patch.object(google_calendar, "SERVICE_ACCOUNT_PATH", None),
            ):
                self.assertTrue(google_calendar.token_exists())
                result = verifier._action("calendar_auth_regression", str(uuid4()))
                self.assertEqual(result["status"], "pass", result["detail"])

    def test_calendar_fixture_actions_keep_test_oauth_and_exclude_live_targets(self):
        settings = {"CORA_GOOGLE_CALENDAR_ID": "another-calendar",
                    "CORA_VERIFY_CALENDAR_TOKEN_PATH": "/fixtures/token.json"}
        with patch.dict(os.environ, {**LIVE, "CORA_GOOGLE_CALENDAR_SERVICE_ACCOUNT_PATH": "/state/service.json"}, clear=True):
            for action in ("calendar_check", "calendar_cleanup"):
                with self.subTest(action=action):
                    env = verifier._child_env(action, settings)
                    self.assertNotIn("CORA_GOOGLE_CALENDAR_SERVICE_ACCOUNT_PATH", env)
                    self.assertNotIn("CORA_GOOGLE_CALENDAR_ID", env)
                    self.assertEqual(env["CORA_VERIFY_CALENDAR_TOKEN_PATH"], "/fixtures/token.json")
                    self.assertEqual(env["CORA_GOOGLE_CALENDAR_TOKEN_PATH"], LIVE["CORA_GOOGLE_CALENDAR_TOKEN_PATH"])


if __name__ == "__main__":
    unittest.main()
