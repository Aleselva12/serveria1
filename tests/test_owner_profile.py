"""The owner profile reaches every agent prompt, bounded and fail-safe."""
import os
import unittest
from threading import RLock
from types import SimpleNamespace
from unittest.mock import patch

from core.prompt_context import PROFILE_HEADER, owner_profile, with_permanent_context

PROFILE = {"version": 4, "content": "  Ale gioca a scacchi e guarda serie gialle.  "}


def stored(context=PROFILE, configured=True):
    return (patch("core.infra.database.database_configured", return_value=configured),
            patch("core.domain.system_context.get_system_context", return_value=context))


class OwnerProfileTests(unittest.TestCase):
    def render(self, *args, context=PROFILE, configured=True, **kwargs):
        db, get = stored(context, configured)
        with db, get as read:
            return with_permanent_context(*args, **kwargs), read

    def test_profile_is_in_every_agent_prompt(self):
        prompt, _ = self.render("base")
        self.assertIn(PROFILE_HEADER + "\nAle gioca a scacchi e guarda serie gialle.", prompt)
        self.assertIn("non concede permessi", prompt)
        self.assertLess(prompt.index("CURRENT SERVER TIME"), prompt.index(PROFILE_HEADER))

    def test_empty_disabled_or_unrequested_profile_adds_nothing(self):
        self.assertNotIn(PROFILE_HEADER, self.render("base", context={"version": 1, "content": " "})[0])
        prompt, read = self.render("base", profile=False)
        self.assertNotIn(PROFILE_HEADER, prompt)
        read.assert_not_called()
        for env in ({"CORA_OWNER_PROFILE": "0"}, {"CORA_OWNER_PROFILE_CHARS": "0"}):
            with patch.dict(os.environ, env):
                self.assertNotIn(PROFILE_HEADER, self.render("base")[0])
        prompt, read = self.render("base", configured=False)
        self.assertNotIn(PROFILE_HEADER, prompt)
        read.assert_not_called()

    def test_long_profile_is_cut_and_logged(self):
        with patch.dict(os.environ, CORA_OWNER_PROFILE_CHARS="10"), patch("core.infra.logging.log_event") as log:
            prompt, _ = self.render("base")
        self.assertTrue(prompt.endswith("\nAle gioca […]"))
        self.assertEqual(log.call_args.kwargs["status"], "truncated")

    def test_database_failure_does_not_stop_the_request(self):
        with (patch("core.infra.database.database_configured", return_value=True),
              patch("core.domain.system_context.get_system_context", side_effect=RuntimeError("down")),
              patch("core.infra.logging.log_event") as log):
            self.assertNotIn(PROFILE_HEADER, with_permanent_context("base"))
        self.assertEqual(log.call_args.kwargs["data"], {"error_type": "RuntimeError"})

    def test_one_snapshot_per_run_for_all_delegated_agents(self):
        from core.runtime import current_run
        run = SimpleNamespace(lock=RLock(), timings={})
        token = current_run.set(run)
        try:
            db, get = stored()
            with db, get as read:
                first, second = owner_profile(), owner_profile()
        finally:
            current_run.reset(token)
        self.assertEqual(first, second)
        read.assert_called_once()
        self.assertEqual(run.timings["owner_profile_version"], 4)


class SupervisorProfileTests(unittest.TestCase):
    def prompt(self, text, manual=None):
        import graph
        db, get = stored()
        with (db, get as read, patch("core.domain.context_memory.pinned_cards", return_value=[]),
              patch("core.domain.context_memory.preload", return_value=("", "empty")),
              patch("core.intent_router.semantic", return_value=(None, "offline"))):
            prompt, data, *_ = graph._runtime_system_prompt([], text, manual)
        return prompt, data, read

    def test_profile_in_chat_but_not_with_manual_tools_or_opt_out(self):
        self.assertIn(PROFILE_HEADER, self.prompt("ciao")[0])
        self.assertNotIn(PROFILE_HEADER, self.prompt("Scrivimi una poesia", [])[0])
        self.assertNotIn(PROFILE_HEADER, self.prompt("Rispondi senza memoria: chi è Dante?")[0])

    def test_owner_page_does_not_load_the_profile_twice(self):
        prompt, data, read = self.prompt("Cosa sai di me?")
        self.assertEqual(prompt.count("Ale gioca a scacchi"), 1)
        self.assertNotIn("OWNER-MAINTAINED CONTEXT", data)
        read.assert_called_once()

    def test_specialists_receive_the_profile(self):
        from email_agent import email_graph
        db, get = stored()
        with db, get:
            self.assertIn(PROFILE_HEADER, email_graph.prepare_prompt({"messages": []})["system_prompt"])


if __name__ == "__main__":
    unittest.main()
