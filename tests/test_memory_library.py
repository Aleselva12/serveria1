import json
import os
import unittest
from unittest.mock import patch
from uuid import uuid4

from psycopg.types.json import Jsonb
from pydantic import ValidationError

from core.domain import memory_library as library
from core.domain.episodes import create_episode
from core.domain.memory import MemoryConflict
from core.infra import database
from core.infra.run_lifecycle import create_run, transition_run
from deploy.verify_nodes import run


def card(scope, slug, **changes):
    fields = dict(title="Piano ServerIa2", description="Decisione di progetto",
                  content="Decisione originale", kind="decision")
    return library.CardCreate(scope=scope, slug=slug, **{**fields, **changes})


class MemoryLibraryContractTests(unittest.TestCase):
    def test_approved_claim_needs_evidence_and_valid_dates(self):
        scope = "azienda/serveria2"
        with self.assertRaises(ValidationError):
            card(scope, "decisione", assertion="observation", state="approved")
        with self.assertRaises(ValidationError):
            card(scope, "decisione", valid_from="2026-01-01T12:00")
        with self.assertRaises(ValidationError):
            card("azienda/../altro", "decisione")
        self.assertEqual(card(scope, "decisione", assertion="inference").state, "draft")
        self.assertEqual(library.visible_scopes(scope), ["global", "azienda", scope])

    def test_run_check_always_cleans_generated_scope(self):
        responses = [{"status": "pass"}, {"status": "fail"}, {"status": "pass"}]
        with (
            patch.dict(os.environ, {"CORA_DATABASE_URL": "configured"}),
            patch("deploy.verify_nodes._child", side_effect=responses) as child,
        ):
            self.assertEqual(run("memory_library_e2e")["status"], "fail")
        self.assertEqual([call.args[0] for call in child.call_args_list],
                         ["library_write", "library_read", "library_cleanup"])
        self.assertEqual(len({call.args[1] for call in child.call_args_list}), 1)


@unittest.skipUnless(os.getenv("CORA_RUNTIME_TEST_DATABASE_URL"), "Requires disposable PostgreSQL+pgvector")
class MemoryLibraryPostgresTests(unittest.TestCase):
    def setUp(self):
        if database.DATABASE_URL != os.environ["CORA_RUNTIME_TEST_DATABASE_URL"]:
            self.fail("CORA_DATABASE_URL must equal the disposable test database URL")
        self.root = f"test-library-{uuid4()}"
        self.project = self.root + "/serveria2"
        self.other = self.root + "/sibling"
        self.addCleanup(self.remove_cards)

    def remove_cards(self):
        with database.db_connection() as conn:
            conn.execute("DELETE FROM memory_cards WHERE scope = ANY(%s)",
                         ([self.root, self.project, self.other],))

    def test_sender_matches_complete_visible_addresses_only(self):
        from core.domain.context_memory import sender_cards

        email = f"cliente+{uuid4()}@example.invalid"
        for scope, slug, content, state in (
            (self.project, "match", f"Contatto <{email.upper()}>", "approved"),
            (self.project, "other", "x" + email, "approved"),
            (self.project, "draft", email, "draft"),
            (self.other, "private", email, "approved"),
        ):
            library.save_card(card(scope, slug, content=content, state=state))
        with patch.dict(os.environ, CORA_MEMORY_SCOPE=self.project):
            self.assertEqual(len(sender_cards(email)["cards"]), 1)
            self.assertEqual(sender_cards("")["status"], "invalid_sender")
            self.assertEqual(sender_cards("absent-" + email)["status"], "no_visible_match")

    def test_revision_scope_links_and_export(self):
        parent = library.save_card(card(self.root, "shared"))
        unrelated = library.save_card(card(self.other, "shared"))
        scoped = library.save_card(card(self.project, "shared"))
        with self.assertRaises(MemoryConflict):
            library.save_card(card(self.project, "shared"))
        with self.assertRaises(ValueError):
            library.save_card(card(self.project, "wrong-link", relations=[
                {"kind": "contradicts", "target_id": unrelated["id"]},
            ]))
        self.assertEqual([item["id"] for item in library.list_cards(self.project)], [scoped["id"]])
        self.assertIn(self.root, library.list_scopes(after=self.root[:-1], limit=10))
        revised = library.CardEdit(
            expected_version=1, **{**scoped["document"], "content": "Decisione corretta", "state": "approved",
                                   "relations": [{"kind": "supersedes", "target_id": parent["id"]}]},
        )
        saved = library.save_card(revised, scoped["id"])
        self.assertEqual(saved["version"], 2)
        with self.assertRaises(MemoryConflict):
            library.save_card(revised, scoped["id"])
        self.assertEqual(library.get_card(scoped["id"], 1)["document"]["content"], "Decisione originale")
        self.assertEqual(library.list_cards(self.project, "corretta")[0]["id"], scoped["id"])
        self.assertEqual(library.export_cards(self.project), [saved])
        self.assertFalse(library.export_cards(self.root))
        self.assertFalse(library.export_cards(self.project, after="shared"))
        archived = library.CardEdit(expected_version=2, **{**saved["document"], "state": "archived"})
        library.save_card(archived, scoped["id"])
        self.assertFalse(library.export_cards(self.project))

    def test_import_is_atomic_and_never_overwrites_existing(self):
        existing = library.save_card(card(self.project, "z-keep"))
        bundle = library.StarterDrafts(
            format="serveria-memory-drafts-v1",
            cards=[card(self.project, "a-new"), card(self.project, "z-keep")],
        )
        with self.assertRaises(MemoryConflict):
            library.import_drafts(bundle)
        self.assertEqual(library.get_card(existing["id"]), existing)
        self.assertEqual([row["slug"] for row in library.list_cards(self.project)], ["z-keep"])
        imported = library.import_drafts(library.StarterDrafts(
            format="serveria-memory-drafts-v1", cards=[card(self.project, "a-new")],
        ))
        self.assertEqual(imported[0]["document"]["state"], "draft")
        with self.assertRaises(ValidationError):
            library.StarterDrafts(format="serveria-memory-drafts-v1",
                                  cards=[card(self.project, "bad", state="approved")])

    def test_evidence_is_resolvable_and_exports_exclude_expired(self):
        from core.api.memory_api import run_evidence

        thread_id = uuid4()
        with database.db_connection() as conn:
            conn.execute("INSERT INTO conversations (id) VALUES (%s)", (thread_id,))
        self.addCleanup(self.remove_conversation, thread_id)
        source = create_run(thread_id=str(thread_id))
        run_id = source["id"]
        self.addCleanup(self.remove_run, run_id)
        transition_run(str(run_id), "running")
        transition_run(str(run_id), "completed")
        with database.db_connection() as conn:
            for message, metadata in (
                ("Richiesta originale", {"run_id": str(run_id)}),
                ("Richiesta di un altro run", {"run_id": str(uuid4())}),
                ("Messaggio storico", {}),
            ):
                conn.execute(
                    """INSERT INTO messages (id, conversation_id, role, content, metadata)
                       VALUES (%s, %s, 'user', %s, %s)""",
                    (uuid4(), thread_id, message, Jsonb(metadata)),
                )
        episode = create_episode(title="Decisione", summary="Resoconto derivato",
                                 conversation_id=str(thread_id), metadata={"run_id": str(run_id)})
        with self.assertRaises(ValueError):
            library.save_card(card(self.project, "missing", source_runs=[uuid4()]))
        current = library.save_card(card(self.project, "current", source_runs=[run_id],
                                         state="approved", assertion="observation"))
        library.save_card(card(self.project, "expired", state="approved",
                               valid_until="2000-01-01T00:00:00Z"))
        evidence = run_evidence(run_id, after=0, limit=10)
        self.assertEqual(current["document"]["source_runs"], [str(evidence["run_id"])])
        self.assertEqual(evidence["report"]["status"], "completed")
        self.assertTrue(evidence["events"])
        self.assertEqual([row["content"] for row in evidence["messages"]], ["Richiesta originale"])
        self.assertEqual(evidence["report"]["episode"]["id"], episode["id"])
        self.assertEqual(library.export_cards(self.project), [current])
        from core.domain.context_memory import open_reference
        with patch.dict(os.environ, CORA_MEMORY_SCOPE=self.project):
            found = open_reference("card:" + str(current["id"]))
            source_text = open_reference(found["sources"][0])["text"]
            self.assertIn("Richiesta originale", source_text)
            self.assertNotIn("altro run", source_text)
            self.assertNotIn("storico", source_text)
            self.assertEqual(evidence["derived"]["request"], "Richiesta originale")
            self.assertIn(str(evidence["messages"][0]["id"]), [t["id"] for t in evidence["timeline"]])

    def test_fresh_chat_excludes_decision_superseded_by_pinned_card(self):
        from langchain_core.messages import HumanMessage

        import graph
        from tools import recall_memory_tool

        # No answer in the question or same-thread history. Use a unique subject
        # and a source run belonging to a different conversation.
        subject = "collaudomemoria" + uuid4().hex
        stale, current = "OPZIONE RAME", "OPZIONE COBALTO"
        thread_id = uuid4()
        with database.db_connection() as conn:
            conn.execute("INSERT INTO conversations (id) VALUES (%s)", (thread_id,))
        self.addCleanup(self.remove_conversation, thread_id)
        source = create_run(thread_id=str(thread_id))
        run_id = source["id"]
        self.addCleanup(self.remove_run, run_id)
        transition_run(str(run_id), "running")
        transition_run(str(run_id), "completed")
        original = "Confermo la nuova scelta: " + current
        with database.db_connection() as conn:
            conn.execute(
                """INSERT INTO messages (id, conversation_id, role, content, metadata)
                   VALUES (%s, %s, 'user', %s, %s)""",
                (uuid4(), thread_id, original, Jsonb({"run_id": str(run_id)})),
            )
        old = library.save_card(card(self.project, "old", title=subject,
                                     content=stale, state="approved"))
        new = library.save_card(card(self.project, "new", title=subject, content=current,
                                     state="approved", pinned=True, source_runs=[run_id],
                                     relations=[{"kind": "supersedes", "target_id": old["id"]}]))
        query = "Ricordi cosa avevamo deciso su " + subject + "?"
        current_ref = "card:" + str(new["id"])
        old_ref = "card:" + str(old["id"])
        with (patch.dict(os.environ, CORA_MEMORY_SCOPE=self.project, CORA_SMART_CONTEXT="1",
                         CORA_PINNED_CARDS="1", CORA_CARD_CONTEXT="1"),
              patch("core.domain.embeddings.embed_text", return_value=(None, None)),
              patch("core.intent_router.semantic", return_value=(None, "offline"))):
            state = graph.prepare_turn({"messages": [HumanMessage(content=query)]})
            prompt = state["system_prompt"] + state["memory_context"] + state["recall_block"]
            self.assertIn(current, prompt)
            self.assertIn(current_ref, prompt)
            self.assertNotIn(stale, prompt)
            self.assertNotIn(old_ref, prompt)
            self.assertIn("recall_memory_tool", state["selected_tool_names"])
            opened = json.loads(recall_memory_tool.invoke({"ref": current_ref}))
            self.assertEqual(opened["text"], current)
            self.assertEqual(opened["sources"], ["run:" + str(run_id)])
            evidence = json.loads(recall_memory_tool.invoke({"ref": opened["sources"][0]}))
            self.assertIn(original, evidence["text"])
            absent = "Ricordi cosa avevamo deciso su assente" + uuid4().hex + "?"
            empty_state = graph.prepare_turn({"messages": [HumanMessage(content=absent)]})
            self.assertNotIn("Ricordi candidati", empty_state["memory_context"] + empty_state["recall_block"])
            self.assertEqual(json.loads(recall_memory_tool.invoke(
                {"query": absent, "contextual": True})), [])

    def remove_run(self, run_id):
        with database.db_connection() as conn:
            conn.execute("DELETE FROM domain_events WHERE root_run_id = %s", (run_id,))
            conn.execute("DELETE FROM runtime_runs WHERE id = %s", (run_id,))

    def remove_conversation(self, thread_id):
        with database.db_connection() as conn:
            conn.execute("DELETE FROM episodes WHERE conversation_id = %s", (thread_id,))
            conn.execute("DELETE FROM conversations WHERE id = %s", (thread_id,))
