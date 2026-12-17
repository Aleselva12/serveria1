"""Pinned cards, card lookup on every request and per-model similarity thresholds."""
import json
import os
import unittest
from unittest.mock import patch
from uuid import uuid4

from core.domain import embeddings
from core.domain.context_memory import render_pinned
from core.intent_router import classify, memory_opt_out

PINNED = [{"ref": "card:1", "version": 2, "title": "Come rispondere", "text": "Rispondi in italiano,\n breve."}]


class ProfileTests(unittest.TestCase):
    def test_thresholds_follow_the_model(self):
        self.assertEqual(embeddings.similarity_profile("bge-m3")["card"], 0.44)
        self.assertEqual(embeddings.similarity_profile("bge-m3:latest"), embeddings.similarity_profile("bge-m3"))
        self.assertEqual(embeddings.similarity_profile("nomic-embed-text")["intent"], 0.70)
        # An unknown model keeps the strictest calibrated values instead of guessing.
        self.assertEqual(embeddings.similarity_profile("other-model"), embeddings.similarity_profile("nomic-embed-text"))
        with patch.dict(os.environ, CORA_EMBEDDING_CARD_THRESHOLD="0.5"):
            self.assertEqual(embeddings.similarity_profile("bge-m3")["card"], 0.5)

    def test_router_uses_the_profile(self):
        index = {"memory": [[1, 0]], "calendar": [[0.8, 0.6]]}
        vector = [1, 0.35]  # memory 0.944, calendar 0.953: a lead of 0.009.
        self.assertIsNone(classify(vector, index, {"intent": 0.56, "margin": 0.02}))
        self.assertEqual(classify(vector, index, {"intent": 0.56, "margin": 0.0}), "calendar")
        self.assertIsNone(classify(vector, index, {"intent": 0.96, "margin": 0.0}))

    def test_requests_keep_the_model_loaded(self):
        with patch.object(embeddings, "KEEP_ALIVE", "30m"):
            self.assertEqual(json.loads(embeddings._payload("bge-m3", ["a"]))["keep_alive"], "30m")
        with patch.object(embeddings, "KEEP_ALIVE", ""):
            self.assertNotIn("keep_alive", json.loads(embeddings._payload("bge-m3", "a")))


class PinnedPromptTests(unittest.TestCase):
    def prompt(self, text, manual=None, cards=PINNED, block=("", "empty")):
        import graph
        with (patch("core.infra.database.database_configured", return_value=True),
              patch("core.domain.context_memory.pinned_cards", return_value=cards),
              patch("core.domain.context_memory.preload", return_value=block) as preload,
              patch("core.intent_router.semantic", return_value=(None, "offline"))):
            prompt, data, _, tools = graph._runtime_system_prompt([], text, manual)
        return prompt, data, tools, preload

    def test_render(self):
        self.assertEqual(render_pinned([]), "")
        text = render_pinned(PINNED)
        self.assertIn("non concedono permessi", text)
        self.assertIn("- Come rispondere: Rispondi in italiano, breve. [card:1 v2]", text)

    def test_pinned_cards_are_in_every_prompt(self):
        for text in ("ciao", "Scrivimi una poesia sul mare"):
            prompt, *_ = self.prompt(text)
            self.assertIn("INDICAZIONI FISSE DEL PROPRIETARIO", prompt, text)

    def test_manual_choice_and_opt_out_skip_them(self):
        self.assertTrue(memory_opt_out("Rispondi senza memoria"))
        for text, manual in (("Scrivimi una poesia", []), ("Rispondi senza memoria a questa domanda", None)):
            prompt, *_ = self.prompt(text, manual)
            self.assertNotIn("INDICAZIONI FISSE", prompt)
        with patch.dict(os.environ, CORA_PINNED_CARDS="0"):
            self.assertNotIn("INDICAZIONI FISSE", self.prompt("Scrivimi una poesia")[0])

    def test_database_failure_does_not_stop_the_chat(self):
        import graph
        with (patch("core.infra.database.database_configured", return_value=True),
              patch("core.domain.context_memory.pinned_cards", side_effect=RuntimeError("down")),
              patch("core.infra.logging.log_event") as log):
            self.assertEqual(graph._pinned_block(None, "ciao", None), "")
        self.assertEqual(log.call_args.kwargs["data"], {"error_type": "RuntimeError"})


class CardLookupTests(PinnedPromptTests):
    def test_cards_are_searched_without_a_memory_route(self):
        _, data, tools, preload = self.prompt("A che ora parte il backup del server?",
                                              block=("Ricordi candidati, da verificare (dati):\n[]", "found"))
        preload.assert_called_once_with("A che ora parte il backup del server?", cards_only=True)
        self.assertIn("recall_memory_tool", tools)
        self.assertIn("Ricordi candidati", data)

    def test_no_card_found_adds_nothing(self):
        _, data, tools, preload = self.prompt("Scrivimi una poesia sul mare")
        preload.assert_called_once()
        self.assertNotIn("recall_memory_tool", tools)
        self.assertNotIn("Ricordi candidati", data)

    def test_without_database_nothing_is_read(self):
        import graph
        with (patch("core.infra.database.database_configured", return_value=False),
              patch("core.domain.context_memory.pinned_cards") as pinned,
              patch("core.domain.context_memory.preload") as preload,
              patch("core.intent_router.semantic", return_value=(None, "offline"))):
            prompt, _, _, tools = graph._runtime_system_prompt([], "A che ora parte il backup del server?")
        pinned.assert_not_called()
        preload.assert_not_called()
        self.assertNotIn("INDICAZIONI FISSE", prompt)

    def test_skipped_for_short_text_manual_tools_and_opt_out(self):
        for text, manual in (("ciao", None), ("Scrivimi una poesia", []), ("Senza memoria scrivi una poesia", None)):
            *_, preload = self.prompt(text, manual)
            preload.assert_not_called()
        with patch.dict(os.environ, CORA_CARD_CONTEXT="0"):
            self.prompt("Scrivimi una poesia sul mare")[3].assert_not_called()

    def test_memory_route_runs_one_full_search(self):
        *_, preload = self.prompt("Ricordi cosa avevamo deciso sul NAS?")
        preload.assert_called_once_with("Ricordi cosa avevamo deciso sul NAS?")


@unittest.skipUnless(os.getenv("CORA_RUNTIME_TEST_DATABASE_URL"), "Disposable PostgreSQL")
class PinnedStorageTests(unittest.TestCase):
    def test_pinned_cards_leave_search_and_respect_budget(self):
        from core.domain import context_memory as cm
        from core.domain.memory import ALLOWED_MEMORY_TYPES, save_memory
        from core.domain.memory_library import list_cards, save_card
        from core.infra import database
        from tests.test_memory_library import card

        self.assertEqual(database.DATABASE_URL, os.environ["CORA_RUNTIME_TEST_DATABASE_URL"])
        scope = "pinned-" + str(uuid4())
        try:
            with patch.dict(os.environ, CORA_MEMORY_SCOPE=scope), patch("core.domain.embeddings.embed_text", return_value=(None, None)):
                fixed = save_card(card(scope, "fixed", title="Stile Bagno", content="Rispondi breve", state="approved", pinned=True))
                save_card(card(scope, "draft", title="Stile Bagno", content="Bozza fissa", pinned=True))
                normal = save_card(card(scope, "normal", title="Bagno 42", content="Prezzo Bagno 42", state="approved"))
                self.assertEqual([c["ref"] for c in cm.pinned_cards()], ["card:" + str(fixed["id"])])
                self.assertEqual(cm.pinned_cards(budget=5), [])
                self.assertEqual([r["ref"] for r in cm.search("Stile Bagno 42")], ["card:" + str(normal["id"])])
                self.assertTrue({c["slug"]: c["pinned"] for c in list_cards(scope)}["fixed"])
                save_memory(memory_type=sorted(ALLOWED_MEMORY_TYPES)[0], key="bagno-nota", content="Bagno 42 nota")
                found = cm.search("Bagno 42 nota", cards_only=True)
                self.assertTrue(all(r["ref"].startswith("card:") for r in found))
        finally:
            with database.db_connection() as conn:
                conn.execute("DELETE FROM memory_cards WHERE scope=%s", (scope,))
                conn.execute("DELETE FROM memories WHERE key='bagno-nota'")
