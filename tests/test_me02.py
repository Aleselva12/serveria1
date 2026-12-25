import os
import unittest
from unittest.mock import patch

from core.intent_router import memory_opt_out
from core.runtime import Run, current_run


class Profile(unittest.TestCase):
    def test_request_bound(self):
        # The offline deployment suite has no PostgreSQL journal or policy store.
        # Keep the real dispatch, default permissions and memory checks.
        if not os.getenv("CORA_DATABASE_URL", "").strip():
            self.enterContext(patch("core.infra.operation_journal.begin", return_value=None))
            self.enterContext(patch("core.permissions.policy_overrides", return_value={}))
        import graph
        from audio_agent import audio_graph
        from email_agent import email_graph
        from programmer_agent import programmer_graph as pg
        from search_agent import search_graph
        from structure_agent import structure_graph
        from tools import context_page_tool, owner_context_tool, recall_memory_tool
        for text,manual,allowed in [("Senza memoria, cosa sai di me?",None,False),
                                     ("Cosa sai di me?",[],False),("Ciao",None,True)]:
            run=Run(thread_id="test")
            token=current_run.set(run)
            try:
                with (patch("core.infra.database.database_configured",return_value=True),
                      patch("core.domain.system_context.get_system_context",return_value=dict(version=1,content="ME02-test")) as read,
                      patch("core.domain.context_memory.pinned_cards",return_value=[]),
                      patch("core.domain.context_memory.preload",return_value=("","empty")),
                      patch("core.intent_router.semantic",return_value=(None,"offline")),
                      patch.object(pg.context_manager,"enabled",return_value=False),
                      patch.object(pg.ws,"current",return_value="test"),
                      patch.object(pg.ws,"manifest",return_value={}),
                      patch.object(pg.ws,"summary",return_value={})):
                    p,d,_,names=graph._runtime_system_prompt([],text,manual)
                    self.assertEqual("ME02-test" in (p+d),allowed)
                    for agent in (email_graph,search_graph,audio_graph,structure_graph,pg):
                        prompt=agent.prepare_prompt({"messages":[]})["system_prompt"]
                        self.assertEqual("ME02-test" in prompt,allowed,agent.__name__)
                    self.assertEqual(read.call_count,int(allowed))
                    if memory_opt_out(text):
                        self.assertNotIn("owner_context_tool",names)
                        self.assertNotIn("recall_memory_tool",names)
                        for tool,args in [(owner_context_tool,{}),(context_page_tool,{"page_id":"owner_context"}),(recall_memory_tool,{"query":"x"})]:
                            self.assertIn("unavailable",tool.invoke(args))
                        read.assert_not_called()
            finally:
                current_run.reset(token)

    def test_forms(self):
        for text in ("senza memoria", "non usare il mio profilo","ignora le mie memorie", "non consultare i ricordi"):
            self.assertTrue(memory_opt_out(text))
        self.assertFalse(memory_opt_out("memoria RAM del server"))


@unittest.skipUnless(os.getenv('CORA_RUNTIME_TEST_DATABASE_URL') and os.getenv('CORA_RUNTIME_TEST_DATABASE_URL')==os.getenv('CORA_DATABASE_URL'), "isolated db")
class Review(unittest.TestCase):
    def setUp(self):
        from tests import test_hybrid_memory as fixture
        self.h=fixture.Hybrid()
        self.h.setUp()

    def test_close_only_once(self):
        from core.domain.hybrid_memory import consolidate
        h=self.h
        a=h.turn(h.a,"Il NAS contiene l'archivio del laboratorio")
        b=h.turn(h.new,"Il backup viene eseguito la notte")
        h.turn(h.b,"Il backup di un altro progetto")
        h.turn(h.a,"NAS archivio privato",memory_excluded=True)
        end=h.turn(h.new,"Lavoro concluso.")
        card=consolidate(end)["document"]
        self.assertEqual((card["state"],card["assertion"]),("draft","inference"))
        self.assertEqual(set(card["source_runs"]),{a,b,end})
        self.assertIn("ripristino",card["content"])
        self.assertIsNone(consolidate(end))
        self.assertIsNone(consolidate(h.turn(h.new,"Lavoro concluso.")))

    def test_no_evidence(self):
        from core.domain.hybrid_memory import consolidate
        h=self.h
        h.turn(h.new,"I backup sono sul disco")
        h.turn(h.a,"NAS archivio",memory_excluded=True)
        h.turn(h.b,"NAS archivio")
        self.assertIsNone(consolidate(h.turn(h.a,"Progetto chiuso")))

    def test_review_not_replacement(self):
        from core.domain.hybrid_memory import consolidate
        from core.domain.memory_library import get_card
        h=self.h
        a=consolidate(h.turn(h.a,"Ho deciso di usare Btrfs per archivio laboratorio"))
        b=consolidate(h.turn(h.new,"Ho deciso di usare EXT4 per archivio laboratorio"))
        self.assertEqual(b["document"]["state"],"draft")
        self.assertEqual(b["document"]["relations"],[dict(kind="relates_to",target_id=str(a["id"]))])
        self.assertEqual(get_card(a["id"])["document"]["state"],"approved")
