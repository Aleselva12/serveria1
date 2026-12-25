"""ME-01. Run only against a disposable PostgreSQL instance."""
import os
import unittest
from unittest.mock import patch
from uuid import uuid4

from core.domain import context_memory as cm
from core.domain import memory_library as lib
from core.runtime_context import bind_runtime
from tests import test_hybrid_memory as fixture


@unittest.skipUnless(os.getenv("CORA_RUNTIME_TEST_DATABASE_URL") and
                     os.getenv("CORA_RUNTIME_TEST_DATABASE_URL")==os.getenv("CORA_DATABASE_URL"),
                     "requires isolated database")
class Evidence(unittest.TestCase):
    def setUp(self):
        self.h = fixture.Hybrid()
        self.h.setUp()
        self.enterContext(bind_runtime("", self.h.new))
        self.enterContext(patch("core.domain.embeddings.embed_text", return_value=(None, None)))

    def card(self, body, sources=(), previous=None, **kw):
        return lib.save_card(lib.CardCreate(scope=cm.scopes()[-1], slug=str(uuid4()),
            title="Consegna Faro", description="Piano", kind="decision", content=body,
            state="approved", source_runs=list(sources), relations=[
                dict(kind="supersedes", target_id=previous["id"])] if previous else [], **kw))

    def test_exact_pointers_no_obsolete_content(self):
        old = self.h.turn(self.h.a, "Faro consegna martedì")
        now = self.h.turn(self.h.a, "Faro consegna giovedì")
        a = self.card("martedì", [old])
        b = self.card("giovedì", [now], a)
        item = cm.search("consegna Faro", cards_only=True)[0]
        self.assertEqual(item["ref"], "card:"+str(b["id"]))
        self.assertEqual(item["sources"], ["run:"+now])
        self.assertEqual(item["supersedes"], ["card:"+str(a["id"])])
        self.assertIn("giovedì", cm.open_reference(item["sources"][0])["text"])
        self.assertNotIn("martedì", str(cm.search("consegna Faro")))
        self.assertEqual(cm.open_reference(item["supersedes"][0]), {"status":"unavailable"})

    def test_reject_invisible_links(self):
        excluded = self.h.turn(self.h.a, "Escluso", memory_excluded=True)
        other = self.h.turn(self.h.b, "Segreto")
        archived = self.h.turn(self.h.thread(self.h.p), "Archivio")
        with fixture.db_connection() as c:
            c.execute("UPDATE conversations SET archived=true WHERE id::text=(SELECT thread_id FROM runtime_runs WHERE id=%s)", (archived,))
        self.card("giovedì", [excluded,other,archived])
        item = cm.search("consegna Faro", cards_only=True)[0]
        self.assertNotIn("sources", item)
        self.assertEqual(cm.open_reference(item["ref"])["sources"], [])

    def test_manual_card_without_source(self):
        self.card("giovedì")
        item = cm.search("consegna Faro", cards_only=True)[0]
        self.assertNotIn("sources", item)
        self.assertIn("Messaggio originale non disponibile", item["source_status"])
        self.assertFalse(cm.search("Lucchetto Orione 8932"))

    def test_low_budget_keeps_whole_pointer(self):
        refs = ["run:"+str(uuid4()) for i in range(10)]
        item = cm.compact([dict(ref="card:"+str(uuid4()),text="G"*360,sources=refs)],budget=360)[0]
        self.assertEqual(item["sources"], refs[:1])


    def test_revision_on_same_card(self):
        old = self.h.turn(self.h.a, "Consegna Faro venerdì")
        new = self.h.turn(self.h.a, "Consegna Faro sabato")
        a = self.card("venerdì", [old])
        updated = dict(a["document"], content="sabato", source_runs=[new])
        lib.save_card(lib.CardEdit(expected_version=1, **updated), a["id"])
        item = cm.search("consegna Faro", cards_only=True)[0]
        self.assertEqual(item["version"], 2)
        self.assertEqual(item["sources"], ["run:"+new])
        self.assertNotIn("supersedes", item)
        self.assertEqual(cm.open_reference("run:"+old), {"status":"unavailable"})

    def test_hybrid_review_and_confirmation(self):
        original = self.h.turn(self.h.a, "Ho deciso di consegnare il progetto Faro il martedì")
        a = fixture.consolidate(original)
        self.assertEqual(a["document"]["state"],"approved")
        update = self.h.turn(self.h.a, "Ho deciso di consegnare il progetto Faro il giovedì")
        b = fixture.consolidate(update)
        self.assertEqual(b["document"]["state"],"draft")
        self.assertEqual(cm.search("consegnare Faro", cards_only=True)[0]["sources"], ["run:"+original])
        approved = dict(b["document"], state="approved", kind="decision",
                        relations=[dict(kind="supersedes", target_id=a["id"])])
        lib.save_card(lib.CardEdit(expected_version=1, **approved), b["id"])
        item = cm.search("consegnare Faro", cards_only=True)[0]
        self.assertEqual(item["sources"], ["run:"+update])
        self.assertEqual(item["supersedes"], ["card:"+str(a["id"])])
        self.assertEqual(cm.open_reference("run:"+original), {"status":"unavailable"})
