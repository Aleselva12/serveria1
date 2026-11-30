"""Cora's terminal_e2e check reads the terminal service's credential-free SSH probe."""
import io
import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from core import additional_verifications as checks


def answer(status, body):
    def opener(url, timeout):
        payload = io.BytesIO(json.dumps(body).encode())
        if status != 200:
            raise HTTPError(url, status, "x", {}, payload)
        return payload
    return opener


class TerminalHealthCheckTests(unittest.TestCase):
    def setUp(self):
        resolve = patch("socket.getaddrinfo", return_value=[object()])
        resolve.start()
        self.addCleanup(resolve.stop)

    def test_ok_passes_and_says_the_real_login_is_untested(self):
        state, detail = checks.terminal_health(answer(200, {"status": "ok", "ssh": "ok"}))
        self.assertEqual(state, "pass")
        self.assertIn("login reale non provato", detail)

    def test_each_failure_code_fails_with_its_own_reason(self):
        for code in ("host_key_mismatch", "password_not_offered", "unreachable", "not_configured", "unexpected_login"):
            with self.subTest(code=code):
                state, detail = checks.terminal_health(answer(503, {"status": "fail", "ssh": code}))
                self.assertEqual((state, detail), checks.TERMINAL_RESULTS[code])

    def test_not_installed_is_unknown_and_down_is_fail(self):
        with patch("socket.getaddrinfo", side_effect=OSError("no such host")):
            self.assertEqual(checks.terminal_health(answer(200, {}))[0], "unknown")
        def down(url, timeout):
            raise ConnectionRefusedError()
        self.assertEqual(checks.terminal_health(down)[0], "fail")

    def test_registered_as_periodic_check(self):
        from core.health_catalog import CATALOG
        from core.verify.project_checks import _PROBES
        self.assertEqual(CATALOG["terminal_e2e"]["intervalSeconds"], 900)
        self.assertIn("terminal_e2e", _PROBES)
        self.assertIn("terminal_e2e", checks.DIRECT)


if __name__ == "__main__":
    unittest.main()
