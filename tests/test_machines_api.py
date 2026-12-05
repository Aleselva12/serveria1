"""Tests for the deliberately non-executing first Machines phase."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from pydantic import ValidationError

from core.api import machines_api as machines


class MachinesTests(unittest.TestCase):
    def test_worker_probe_does_not_promote_invalid_health_responses(self):
        from unittest.mock import Mock
        valid = 'desktop.tail7b83c3.ts.net'
        class Response:
            status = 200
            def __init__(self, payload):
                self.payload = payload
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self, limit): return self.payload
        cases = [
            (b'invalid-json', False),
            (b'{"protocol":"old","execution_enabled":false,"capabilities":[]}', False),
            (b'{"protocol":"cora-worker-v1","execution_enabled":true}', False),
            (b'{"protocol":"cora-worker-v1","execution_enabled":false,"capabilities":["chat"]}', True),
        ]
        with patch.dict(os.environ, {"CORA_TAILSCALE_DNS_SUFFIX": "tail7b83c3.ts.net"}):
            for payload, expected in cases:
                with self.subTest(payload=payload):
                    opener=Mock()
                    opener.open.return_value=Response(payload)
                    with patch.object(machines, 'build_opener', return_value=opener):
                        ready, capabilities = machines._probe(valid)
                    self.assertEqual(ready, expected)
                    if expected:
                        self.assertEqual(capabilities, ['chat'])
                    else:
                        self.assertEqual(capabilities, [])

    def test_registration_is_persistent_and_idempotent(self):
        with tempfile.TemporaryDirectory() as root:
            with patch.dict(os.environ, {"CORA_MACHINES_REGISTRY_FILE": str(Path(root) / "machines.json")}, clear=False):
                candidate = machines.MachineRegistration(name="Desktop", fqdn="Desktop.tail7b83c3.ts.net")
                self.assertEqual(candidate.fqdn, "desktop.tail7b83c3.ts.net")
                saved = machines.add_machine(candidate)
                self.assertEqual(saved["name"], "Desktop")
                with patch.object(machines, "_probe", return_value=(True, [])), patch.object(machines, "_tailscale_devices", return_value=([], None, False)):
                    result = machines.list_machines()
                    self.assertEqual(len(result["machines"]), 2)
                    self.assertTrue(result["machines"][1]["worker_ready"])
                    self.assertEqual(result["machines"][1]["capabilities"], [])
                    self.assertFalse(result["execution_enabled"])
                with self.assertRaises(HTTPException) as conflict:
                    machines.add_machine(candidate)
                self.assertEqual(conflict.exception.status_code, 409)
                self.assertEqual(machines.delete_machine(saved["id"]), {"removed": True})
                self.assertEqual(machines._read(), [])

    def test_rejects_non_tailnet_or_malformed_hosts(self):
        for host in ("localhost", "127.0.0.1", "evil.com", "evil.ts.net@localhost",
                     "http://device.tailnet.ts.net", "device.tailnet.ts.net:443"):
            with self.subTest(host=host), self.assertRaises(ValidationError):
                machines.MachineRegistration(name="Worker", fqdn=host)

    def test_suffix_restricts_registration_to_our_tailnet(self):
        with patch.dict(os.environ, {"CORA_TAILSCALE_DNS_SUFFIX": "tail7b83c3.ts.net"}):
            machines.MachineRegistration(name="Test", fqdn="pc.tail7b83c3.ts.net")
            with self.assertRaises(ValidationError):
                machines.MachineRegistration(name="Test", fqdn="pc.another.ts.net")

    def test_inventory_list_does_not_promote_discovered_devices_to_worker(self):
        with tempfile.TemporaryDirectory() as root:
            with patch.dict(os.environ, {"CORA_MACHINES_REGISTRY_FILE": str(Path(root) / "machines.json")}):
                discovered = [{"id": "123", "name": "laptop.tailnet.ts.net",
                               "fqdn": "laptop.tailnet.ts.net", "online": True}]
                with patch.object(machines, "_tailscale_devices", return_value=(discovered, None, True)):
                    response = machines.list_machines()
                laptop = response["machines"][1]
                self.assertEqual(laptop["type"], "tailnet_device")
                self.assertFalse(laptop["registered"])
                self.assertFalse(laptop["worker_ready"])


    def test_three_profiles_start_off_and_only_owner_settings_can_change(self):
        with tempfile.TemporaryDirectory() as root:
            with patch.dict(os.environ, {"CORA_MACHINES_REGISTRY_FILE": str(Path(root) / "machines.json")}):
                saved = machines.add_machine(machines.MachineRegistration(
                    name="Desktop", fqdn="desktop.tail7b83c3.ts.net"))
                initial = machines._settings(saved)
                self.assertFalse(initial["enabled"])
                self.assertEqual(initial["active_profile"], "heavy")
                self.assertEqual(set(initial["profiles"]), {"heavy", "medium", "light"})
                with patch.object(machines, "_worker_call") as remote:
                    with self.assertRaises(HTTPException) as failure:
                        machines.test_worker_inference(saved["id"])
                    self.assertEqual(failure.exception.status_code, 409)
                    remote.assert_not_called()

                updated = machines.WorkerSettings(
                    enabled=True, active_profile="light",
                    profiles={"heavy": "gpt-oss:20b", "medium": "qwen3:8b-q8_0",
                              "light": "qwen3:4b-q8_0"},
                )
                machines.save_settings(saved["id"], updated)
                remote_responses = [
                    {"models": [{"name": "qwen3:4b-q8_0"}]},
                    {"model": "qwen3:4b-q8_0", "response": "CORA_WORKER_OK"},
                ]
                with patch.object(machines, "_worker_call", side_effect=remote_responses) as remote:
                    result = machines.test_worker_inference(saved["id"])
                self.assertEqual(result["response"], "CORA_WORKER_OK")
                self.assertEqual(remote.call_args.args[2]["model"], "qwen3:4b-q8_0")
                self.assertEqual(machines._find(saved["id"])["active_profile"], "light")
                with self.assertRaises(ValidationError):
                    machines.WorkerSettings(enabled=True, active_profile="heavy",
                                            profiles={"heavy": "ok", "medium": "ok"})

    def test_manual_model_selection_including_qwen_coder(self):
        with tempfile.TemporaryDirectory() as root:
            with patch.dict(os.environ, {"CORA_MACHINES_REGISTRY_FILE": str(Path(root) / "machines.json")}):
                worker = machines.add_machine(machines.MachineRegistration(
                    name="Desktop", fqdn="desktop.tail7b83c3.ts.net"))
                # New machines have no automatic model chosen and start disabled.
                self.assertEqual(machines._settings(worker)["selected_model"], "")
                self.assertFalse(machines._settings(worker)["enabled"])
                models = {"heavy": "gpt-oss:20b", "medium": "qwen3:8b-q8_0",
                          "light": "qwen3:4b-q8_0"}
                coder = "qwen3-coder:30b-a3b-q4_K_M"
                settings = machines.WorkerSettings(enabled=True, active_profile="heavy",
                    profiles=models, selected_model=coder)
                saved = machines.save_settings(worker["id"], settings)
                self.assertEqual(saved["selected_model"], coder)
                replies = [{"models": [{"name": coder}, {"name": "qwen3:8b"}]},
                           {"model": coder, "response": "CORA_WORKER_OK"}]
                with patch.object(machines, "_worker_call", side_effect=replies) as call:
                    result = machines.test_worker_inference(worker["id"])
                self.assertEqual(result["model"], coder)
                self.assertEqual(call.call_args.args[2]["model"], coder)
                # Manually changing model never changes legacy profile assignments.
                newer = machines.WorkerSettings(enabled=True, active_profile="heavy",
                    profiles=models, selected_model="qwen3:8b")
                machines.save_settings(worker["id"], newer)
                self.assertEqual(machines._find(worker["id"])["profiles"], models)
                self.assertEqual(machines._settings(machines._find(worker["id"]))["selected_model"], "qwen3:8b")
                with patch.object(machines, "_worker_call", return_value={"models": [{"name": coder}]}):
                    with self.assertRaises(HTTPException) as error:
                        machines.generate(worker["id"], machines.InferencePrompt(prompt="test", model="qwen3:8b"))
                    self.assertEqual(error.exception.status_code, 409)
                # A test may name any installed model; the saved choice stays as it was.
                replies = [{"models": [{"name": coder}, {"name": "qwen3:8b"}]},
                           {"model": "qwen3:8b", "response": "CORA_WORKER_OK"}]
                with patch.object(machines, "_worker_call", side_effect=replies) as call:
                    result = machines.test_worker_inference(worker["id"], machines.WorkerTest(model=coder))
                self.assertEqual(call.call_args.args[2]["model"], coder)
                self.assertEqual(result["requested_model"], coder)
                self.assertEqual(machines._settings(machines._find(worker["id"]))["selected_model"], "qwen3:8b")

    def test_legacy_profile_selection_is_not_lost(self):
        legacy = {"enabled": True, "active_profile": "light",
                  "profiles": {"heavy": "large", "medium": "mid", "light": "small"}}
        self.assertEqual(machines._settings(legacy)["selected_model"], "small")
        self.assertEqual(machines._settings({"enabled": False})["selected_model"], "")

    def test_offline_toggle_is_independent_of_missing_model_inventory(self):
        with tempfile.TemporaryDirectory() as root:
            with patch.dict(os.environ, {"CORA_MACHINES_REGISTRY_FILE": str(Path(root) / "machines.json")}):
                worker = machines.add_machine(machines.MachineRegistration(
                    name="Desktop", fqdn="desktop.tail7b83c3.ts.net"))
                settings = machines._settings(worker)
                self.assertFalse(settings["enabled"])
                self.assertEqual(settings["selected_model"], "")
                saved = machines.save_settings(worker["id"], machines.WorkerSettings(
                    enabled=True, active_profile=settings["active_profile"],
                    profiles=settings["profiles"], selected_model=""))
                self.assertTrue(saved["enabled"])
                self.assertEqual(saved["selected_model"], "")
                with patch.object(machines, "_worker_call", return_value={"models": []}) as call:
                    with self.assertRaises(HTTPException) as error:
                        machines.test_worker_inference(worker["id"])
                    self.assertEqual(error.exception.status_code, 409)
                    self.assertEqual([c.args[1] for c in call.call_args_list], ["/models"])
                saved = machines.save_settings(worker["id"], machines.WorkerSettings(
                    enabled=False, active_profile=settings["active_profile"],
                    profiles=settings["profiles"], selected_model=""))
                self.assertFalse(saved["enabled"])


    def test_switched_off_pc_gets_a_plain_message(self):
        from unittest.mock import Mock
        from urllib.error import HTTPError, URLError
        machine = {"name": "Desktop", "fqdn": "desktop.tail7b83c3.ts.net"}
        env = {"CORA_WORKER_SHARED_TOKEN": "s" * 48, "CORA_TAILSCALE_DNS_SUFFIX": "tail7b83c3.ts.net"}
        for failure, suffix in ((HTTPError("u", 502, "Bad Gateway", {}, None), "(HTTP 502)"),
                                (URLError("timed out"), "riprova.")):
            with self.subTest(failure=failure), patch.dict(os.environ, env):
                opener = Mock(); opener.open.side_effect = failure
                with patch.object(machines, "build_opener", return_value=opener):
                    with self.assertRaises(HTTPException) as error:
                        machines._worker_call(machine, "/models")
                self.assertIn("Desktop non risponde: il PC è spento", error.exception.detail)
                self.assertTrue(error.exception.detail.endswith(suffix))

    def test_authenticated_worker_requests_require_exact_tailnet(self):
        with patch.dict(os.environ, {"CORA_WORKER_SHARED_TOKEN": "s" * 48,
                                     "CORA_TAILSCALE_DNS_SUFFIX": "tail7b83c3.ts.net"}):
            with self.assertRaises(HTTPException) as fail:
                machines._worker_call({"name": "Unknown", "fqdn": "someone.another.ts.net"},
                                      "/models")
            self.assertEqual(fail.exception.status_code, 503)
        with patch.dict(os.environ, {"CORA_WORKER_SHARED_TOKEN": "s" * 48,
                                     "CORA_TAILSCALE_DNS_SUFFIX": ""}):
            with self.assertRaises(HTTPException) as fail:
                machines._worker_call({"name": "Desktop", "fqdn": "pc.tail7b83c3.ts.net"},
                                      "/models")
            self.assertEqual(fail.exception.status_code, 503)


if __name__ == "__main__":
    unittest.main()
