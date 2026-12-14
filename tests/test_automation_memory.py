import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import UUID, uuid4

from core.domain import automation_drafts as drafts
from core.domain import automation_runs as runs


class ProposalTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        env = patch.dict(os.environ, CORA_AUTOMATION_RUNS_ROOT=str(self.root / "runs"))
        env.start()
        self.addCleanup(env.stop)

    def launch(self, value, mode="live", scope="aziendale"):
        draft = drafts.save_draft({
            "title": "Ordini",
            "nodes": [
                {"id": "start", "kind": "trigger", "label": "Avvio", "x": 0, "y": 0},
                {"id": "out", "kind": "output", "label": "Preferenza", "x": 100, "y": 0,
                 "config": {"destination": "memory", "memoryText": "Telo {{input.colore}}", "memoryScope": scope}},
            ],
            "edges": [{"id": "e", "source": "start", "target": "out"}],
        }, root=self.root / "drafts")
        return runs.process(runs.create_run(draft["id"], 1, mode, {"colore": value}, {}, draft_root=self.root / "drafts"))

    def test_only_live_success_is_reviewable(self):
        record = self.launch("blu")
        self.assertEqual(runs.summary(record)["proposals"], ["out"])
        self.assertEqual(runs.get_run(record["id"])["nodes"]["out"]["proposal"]["content"], "Telo blu")
        for status in ("interrupted", "running", "failed", "cancelled"):
            self.assertFalse(runs.summary(dict(record, status=status)).get("proposals"))
        self.assertNotIn("proposal", self.launch("blu", "dry_run")["nodes"]["out"])

    def test_reject_bulk_and_global(self):
        with self.assertRaises(runs.RunRejected):
            self.launch("blu", scope="global")
        for value in ({"private": "mail"}, ["test"], "x"*2000):
            self.assertEqual(self.launch(value)["status"], "failed")

    @unittest.skipUnless(os.getenv("CORA_RUNTIME_TEST_DATABASE_URL"), "Requires disposable PostgreSQL+pgvector")
    def test_decisions_and_provenance(self):
        from core.domain import automation_memory as archive
        from core.domain import context_memory
        from core.domain import memory_library as library
        from core.infra import database

        self.assertEqual(database.DATABASE_URL, os.environ["CORA_RUNTIME_TEST_DATABASE_URL"])
        value = str(uuid4())
        run = self.launch(value)
        duplicate = self.launch(value.upper())
        uid, other = run["id"], duplicate["id"]

        def cleanup():
            with database.db_connection() as conn:
                conn.execute("DELETE FROM automation_memory_reviews WHERE run_id=ANY(%s)", ([UUID(uid), UUID(other)],))
                conn.execute("""DELETE FROM memory_cards WHERE id IN (SELECT card_id FROM memory_card_versions
                              WHERE document->>'source_automation'=%s)""", (uid,))
        self.addCleanup(cleanup)
        self.assertEqual(len(archive.timeline("pending", 0, 20)["items"]), 2)
        newest = archive.timeline("automation", 0, 1)
        self.assertTrue(newest["more"])
        self.assertEqual(newest["items"][0]["id"], other)
        self.assertEqual(archive.timeline("automation", 1, 1)["items"][0]["id"], uid)
        self.assertNotIn("input", newest["items"][0])
        self.assertTrue(archive.timeline("all", 0, 1)["more"])
        with self.assertRaises(library.MemoryConflict):
            archive.review(uid, "out", "stale", True)
        digest = archive.evidence(uid)["proposals"][0]["fingerprint"]
        card_id = archive.review(uid, "out", digest, True)["card_id"]
        doc = library.get_card(card_id)["document"]
        self.assertEqual(doc["source_automation"], uid)
        self.assertEqual(doc["assertion"], "inference")
        ref = "automation:" + str(card_id)
        with patch.dict(os.environ, CORA_MEMORY_SCOPE="personale"):
            self.assertEqual(context_memory.open_reference(ref)["status"], "unavailable")
        with patch.dict(os.environ, CORA_MEMORY_SCOPE="aziendale"):
            self.assertEqual(context_memory.open_reference(ref)["text"], "Telo " + value)
        with self.assertRaises(library.MemoryConflict):
            archive.review(uid, "out", digest, False)
        with self.assertRaises(library.MemoryConflict):
            library.save_card(library.CardCreate(**doc, scope="global", slug="fake"))
        digest = archive.evidence(other)["proposals"][0]["fingerprint"]
        with self.assertRaises(library.MemoryConflict):
            archive.review(other, "out", digest, True)
        self.assertEqual(len(archive.timeline("pending", 0, 20)["items"]), 1)
        archive.review(other, "out", digest, False)
        self.assertFalse(archive.timeline("pending", 0, 20)["items"])
        library.save_card(library.CardEdit(**dict(doc, state="archived"), expected_version=1), card_id)
        self.assertEqual(archive.evidence(uid)["proposals"][0]["decision"]["state"], "archived")
