import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.api.automation_api import router


class DraftApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {"CORA_AUTOMATION_ROOT": self.tmp.name, "CORA_FILES_TOKEN": "owner-secret"})
        self.env.start()
        app = FastAPI()
        app.include_router(router)
        self.client = TestClient(app)
        self.headers = {"Authorization": "Bearer owner-secret"}
        self.body = {"title": "Prova", "description": "", "nodes": [dict(id="start", kind="trigger", label="Ingresso", x=50, y=50, config={})], "edges": []}

    def tearDown(self):
        self.client.close()
        self.env.stop()
        self.tmp.cleanup()

    def test_collection_summary_is_scoped_and_omits_raw_inputs(self):
        path = "/tools/drafts/overview"
        self.assertEqual(self.client.get(path).status_code, 401)
        self.body["nodes"][0]["config"] = {"area": "business", "input": {"text": "private value"},
                                           "schedule": {"enabled": True, "time": "11:00", "mode": "dry_run"}}
        result = self.client.post("/tools/drafts", json=self.body, headers=self.headers).json()
        broken = Path(self.tmp.name, "broken.json")
        broken.write_text("{", encoding="utf-8")
        with patch("core.api.automation_api.runs.archive_rows", return_value=[
            dict(draft_id=result["id"], status="failed", error="private error", draft_version=1),
            dict(draft_id=result["id"], status="succeeded", draft_version=1),
        ]):
            response = self.client.get(path, headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("private", response.text)
        self.assertEqual(response.json()["damaged"], ["broken.json"])
        row, = response.json()["drafts"]
        self.assertEqual(row["last_run"]["status"], "failed")
        self.assertEqual(row["area"], "business")
        self.assertTrue(row["next_start"])

    def test_owner_auth_protects_reads_and_writes(self):
        self.assertEqual(self.client.get("/tools/drafts").status_code, 401)
        self.assertEqual(self.client.post("/tools/drafts", json=self.body).status_code, 401)
        self.assertEqual(self.client.get("/tools/drafts", headers={"Authorization": "Bearer wrong"}).status_code, 401)

    def test_create_read_update_and_conflict_without_execution(self):
        created = self.client.post("/tools/drafts", json=self.body, headers=self.headers)
        self.assertEqual(created.status_code, 201)
        result = created.json()
        self.assertEqual(result["status"], "draft")
        self.assertEqual(self.client.get("/tools/drafts", headers=self.headers).json()[0]["id"], result["id"])
        url = "/tools/drafts/" + result["id"]
        self.assertEqual(self.client.get(url, headers=self.headers).json()["nodes"], result["nodes"])
        body = {**self.body, "version": 1, "title": "Aggiornata"}
        self.assertEqual(self.client.put(url, json=body, headers=self.headers).status_code, 200)
        self.assertEqual(self.client.put(url, json=body, headers=self.headers).status_code, 409)
        self.assertEqual(self.client.post(url + "/execute", headers=self.headers).status_code, 404)

    def test_invalid_graph_or_unknown_tool_returns_400(self):
        body = {**self.body, "edges": [dict(id="e", source=[], target="start", label="x")]}
        self.assertEqual(self.client.post("/tools/drafts", json=body, headers=self.headers).status_code, 400)
        body = {**self.body, "nodes": [dict(id="tool", kind="tool", label="Missing", x=50, y=50, config={}, tool_id="absent")]}
        self.assertEqual(self.client.post("/tools/drafts", json=body, headers=self.headers).status_code, 400)

    def test_validate_delete_and_duplicate_routes(self):
        checked = self.client.post("/tools/drafts/validate", json=self.body, headers=self.headers)
        self.assertEqual(checked.status_code, 200)
        self.assertIn("Aggiungi un’uscita al flusso.", checked.json()["warnings"])
        self.assertEqual(self.client.get("/tools/drafts", headers=self.headers).json(), [])
        broken = {**self.body, "edges": [dict(id="e", source="start", target="start", label="x")]}
        self.assertEqual(self.client.post("/tools/drafts/validate", json=broken, headers=self.headers).status_code, 400)
        self.assertEqual(self.client.post("/tools/drafts/validate", json=self.body).status_code, 401)
        created = self.client.post("/tools/drafts", json=self.body, headers=self.headers).json()
        url = "/tools/drafts/" + created["id"]
        clone = self.client.post(url + "/duplicate", headers=self.headers)
        self.assertEqual(clone.status_code, 201)
        self.assertEqual(clone.json()["title"], "Copia di Prova")
        self.assertEqual(self.client.delete(url + "?version=2", headers=self.headers).status_code, 409)
        self.assertEqual(self.client.delete(url, headers=self.headers).status_code, 422)
        self.assertEqual(self.client.delete(url + "?version=1").status_code, 401)
        self.assertEqual(self.client.delete(url + "?version=1", headers=self.headers).status_code, 204)
        self.assertEqual(self.client.delete(url + "?version=1", headers=self.headers).status_code, 404)
        self.assertEqual([row["id"] for row in self.client.get("/tools/drafts", headers=self.headers).json()], [clone.json()["id"]])


if __name__ == "__main__":
    unittest.main()
