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

if __name__=="__main__":unittest.main()
