import json
import tempfile
import unittest
from pathlib import Path

from updater.managed_apps import AppManager


class ManagedAppsTests(unittest.TestCase):
    def test_disabled_by_default_and_allowlist(self):
        with tempfile.TemporaryDirectory() as tmp:
            manager=AppManager({"managed_apps_root":tmp})
            state=manager.status()
            self.assertFalse(state["available"])
            self.assertEqual([x["id"] for x in state["apps"]],["magazzino-tele","clienti"])
            self.assertFalse(state["apps"][0]["installed"])
            with self.assertRaises(ValueError):
                manager.submit("magazzino-tele","install")
            with self.assertRaises(ValueError):
                manager.path("not-approved")

    def test_action_rejects_arbitrary_operations(self):
        with tempfile.TemporaryDirectory() as tmp:
            manager=AppManager({"managed_apps_root":tmp,"managed_apps_enabled":True})
            with self.assertRaises(ValueError):
                manager.submit("magazzino-tele","shell")
            with self.assertRaises(ValueError):
                manager.submit("../etc","install")

    def test_configuration_files_are_per_application(self):
        with tempfile.TemporaryDirectory() as tmp:
            manager=AppManager({"managed_apps_root":tmp})
            for key in ("magazzino-tele","clienti"):
                folder=Path(tmp)/key
                (folder/".git").mkdir(parents=True)
                (folder/"deploy").mkdir()
                (folder/"deploy/compose.yml").write_text("services: {}\n")
                (folder/"deploy/.env").write_text("X=1\n")
            apps={x["id"]:x for x in manager.status()["apps"]}
            # Clienti needs only its private .env; Magazzino also needs the schema.
            self.assertTrue(apps["clienti"]["configured"])
            self.assertFalse(apps["magazzino-tele"]["configured"])
            (Path(tmp)/"magazzino-tele/deploy/init").mkdir()
            (Path(tmp)/"magazzino-tele/deploy/init/01-schema.sql").write_text("-- schema\n")
            self.assertTrue({x["id"]:x for x in manager.status()["apps"]}["magazzino-tele"]["configured"])

    def test_discovered_host_must_match_optional_configuration(self):
        manager=AppManager({"managed_apps_tailnet_host":"new.example.ts.net"})
        web={"old.example.ts.net:8083":{"Handlers":{"/":{"Proxy":"http://127.0.0.1:8083"}}}}
        manager._run=lambda *args, **kwargs: json.dumps({"Web":web})
        self.assertIsNone(manager._https_url({"port":8083}))
        web["new.example.ts.net:8083"]=web.pop("old.example.ts.net:8083")
        self.assertEqual(manager._https_url({"port":8083}),"https://new.example.ts.net:8083/")

    def test_https_is_published_through_tailscale_serve(self):
        with tempfile.TemporaryDirectory() as tmp:
            manager=AppManager({"managed_apps_root":tmp})
            item={"port":8083}
            served={}
            calls=[]
            def fake_run(command,cwd=None,timeout=300):
                calls.append(command)
                if command[:3]==["tailscale","serve","status"]:
                    return json.dumps({"Web":served})
                if command[:3]==["tailscale","serve","--bg"]:
                    served["serverale.tail7b83c3.ts.net:8083"]={"Handlers":{"/":{"Proxy":"http://127.0.0.1:8083"}}}
                    return ""
                raise AssertionError(command)
            manager._run=fake_run
            self.assertFalse(manager._https_ready(item))
            self.assertIsNone(manager._ensure_https(item))
            self.assertIn(["tailscale","serve","--bg","--https=8083","http://127.0.0.1:8083"],calls)
            calls.clear()
            # Already published: nothing is changed.
            self.assertIsNone(manager._ensure_https(item))
            self.assertEqual([c[:3] for c in calls],[["tailscale","serve","status"]])

    def test_https_without_permission_explains_the_fix(self):
        with tempfile.TemporaryDirectory() as tmp:
            manager=AppManager({"managed_apps_root":tmp})
            def fake_run(command,cwd=None,timeout=300):
                if command[:3]==["tailscale","serve","status"]:
                    return "{}"
                raise RuntimeError("access denied")
            manager._run=fake_run
            note=manager._ensure_https({"port":8082})
            self.assertIn("tailscale set --operator=",note)
            self.assertIn("--https=8082 http://127.0.0.1:8082",note)

if __name__=="__main__":unittest.main()
