import os
import unittest
from unittest.mock import patch
from uuid import uuid4

from core.context_pages import resolve_context_pages, selected_tool_names
from core.domain.memory_register import project
from core.intent_router import classify, enrich


class RoutingTests(unittest.TestCase):
    def test_paraphrases_read_only(self):
        for text in ("Quale prezzo avevamo concordato con il Bagno 42?",
                     "Ricordi quale prezzo avevamo concordato con il Bagno 42?",
                     "Cosa abbiamo deciso sulla Tesla P40?", "Qual era lo sconto di questo cliente?",
                     "Mi ricordi la data di consegna concordata?", "Riprendi le decisioni della nostra ultima conversazione."):
            pages, _ = enrich(text, resolve_context_pages(text))
            self.assertEqual(selected_tool_names(pages), ["recall_memory_tool"], text)

    def test_semantic_intent_without_trigger(self):
        with patch("core.intent_router.semantic", return_value=("calendar", "semantic")):
            pages, _ = enrich("Sono libero martedì?", [])
        self.assertIn("calendar_list_events", selected_tool_names(pages))

    def test_similarity_requires_confidence_and_margin(self):
        index = {"memory": [[1, 0]], "calendar": [[0, 1]]}
        self.assertEqual(classify([1, 0.1], index), "memory")
        for vector in ([1, 1], [-1, -1], [0, 0], [1]):
            self.assertIsNone(classify(vector, index))

    def test_opt_out_does_not_expose_memory_tools(self):
        text = "Rispondi senza memoria"
        pages, mode = enrich(text, resolve_context_pages(text))
        self.assertNotIn("recall_memory_tool", selected_tool_names(pages))
        self.assertEqual(mode, "off")

    def test_domain_collisions(self):
        with patch("core.intent_router.semantic", return_value=(None, "unavailable")):
            for text, expected in (("Quanto è grande la memoria RAM?", {"system"}),
                                   ("Riassumi le email ricevute oggi", {"email"}),
                                   ("Controlla le mail e gli appuntamenti di oggi", {"email", "calendar"}),
                                   ("Scrivi un preventivo con le condizioni che avevamo concordato", {"email", "memory"})):
                pages, _ = enrich(text, resolve_context_pages(text))
                self.assertEqual({p.id for p in pages}, expected)

    def test_skip(self):
        with patch("core.intent_router.semantic") as model:
            self.assertEqual(enrich("ciao", []), ([], "off"))
            with patch.dict(os.environ, CORA_SMART_CONTEXT="0"):
                self.assertEqual(enrich("Cosa avevamo deciso?", []), ([], "off"))
            model.assert_not_called()

    def test_register_does_not_infer_execution_from_reply(self):
        msgs = [{"role": "assistant", "content": "Fatto", "id": "m", "created_at": "2026-01-02"}]
        events = [{"id": "e", "type": "operation.committed", "timestamp": "2026-01-01",
                   "payload": {"operation_id": "1", "status": "pending", "capability_id": "write"}}]
        result = project(msgs, events, "completed")
        self.assertEqual(result["derived"]["attention"], ["e"])
        self.assertEqual([r["id"] for r in result["timeline"]], ["e", "m"])


@unittest.skipUnless(os.getenv("CORA_RUNTIME_TEST_DATABASE_URL"), "Disposable PostgreSQL")
class RetrievalTests(unittest.TestCase):
    def test_scoped_navigation_and_rank(self):
        from core.domain import context_memory as cm
        from core.domain.memory_library import save_card
        from core.infra import database
        from tests.test_memory_library import card

        self.assertEqual(database.DATABASE_URL, os.environ["CORA_RUNTIME_TEST_DATABASE_URL"])
        scope = "demo-" + str(uuid4())
        try:
            with patch.dict(os.environ, CORA_MEMORY_SCOPE=scope), patch("core.domain.embeddings.embed_text", return_value=(None, None)):
                good = save_card(card(scope, "price", title="Bagno 42", state="approved"))
                draft = save_card(card(scope, "draft", title="Bagno 42"))
                save_card(card(scope, "wrong", title="Bagno 43", state="approved"))
                ref = "card:" + str(good["id"])
                results = cm.search("Bagno 42")
                self.assertEqual([r["ref"] for r in results], [ref])
                self.assertEqual(cm.open_reference(ref)["text"], "Decisione originale")
                import graph
                with patch("core.domain.context_memory.search", return_value=results) as read:
                    _, data, _, tools = graph._runtime_system_prompt([], "Quale prezzo avevamo concordato con il Bagno 42?")
                    self.assertIn(ref, data)
                    self.assertEqual(tools, ["recall_memory_tool"])
                    graph._runtime_system_prompt([], "Cosa avevamo deciso?", [])
                    read.assert_called_once()
                self.assertEqual(cm.open_reference("card:" + str(draft["id"]))["status"], "unavailable")
            import threading

            from core.domain import background_embeddings as worker
            with (patch.dict(os.environ, CORA_MEMORY_SCOPE=scope),
                  patch.object(worker, "_stop", threading.Event()),
                  patch.object(worker, "EMBEDDING_MODEL", "test-cards"),
                  patch.object(worker, "embed_batch", side_effect=lambda texts: [
                      [1.0, 0.0] if "Bagno 42" in t else [0.0, 1.0] for t in texts]),
                  patch("core.domain.embeddings.embed_text", return_value=([1.0, 0.0], "test-cards"))):
                self.assertTrue(worker.index_cards())
                matches = cm.search("listino stabilimento balneare")
                self.assertEqual(matches[0]["ref"], ref)
                self.assertEqual(cm.compact(matches, budget=10), [])
                newer = save_card(card(scope, "price-new", title="Bagno 42", content="Nuova condizione",
                                       state="approved", relations=[{"kind": "supersedes", "target_id": good["id"]}]))
                revised = cm.search("Bagno 42")
                self.assertEqual([r["ref"] for r in revised], ["card:" + str(newer["id"])])
                save_card(card(scope, "disputed", title="Bagno 42", content="Condizione contestata",
                               state="approved", relations=[{"kind": "contradicts", "target_id": newer["id"]}]))
                disputed = cm.search("Bagno 42")
                self.assertEqual(len(disputed), 2)
                self.assertTrue(all(r["warning"] == "contradiction" for r in disputed))
            with patch.dict(os.environ, CORA_MEMORY_SCOPE="global"):
                self.assertEqual(cm.open_reference(ref)["status"], "unavailable")
        finally:
            with database.db_connection() as conn:
                conn.execute("DELETE FROM memory_cards WHERE scope=%s", (scope,))
