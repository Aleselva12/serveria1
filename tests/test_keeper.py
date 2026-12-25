import os
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from core.domain import memory_keeper as k
from tests import test_hybrid_memory as fx


@unittest.skipUnless(os.getenv("CORA_RUNTIME_TEST_DATABASE_URL") and os.getenv("CORA_RUNTIME_TEST_DATABASE_URL")==os.getenv("CORA_DATABASE_URL"),"isolated")
class TestKeeper(unittest.TestCase):
    def setUp(self):
        self.h=fx.Hybrid()
        self.h.setUp()
        self.now=datetime(2026,1,1,4,tzinfo=k.ROME)
        tmp=self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(k,"STATE",Path(tmp)/"keeper.json"))
    def test_schedule(self):
        self.assertEqual(k.tick(self.now.replace(hour=14)),"outside")
        with patch.dict(os.environ,CORA_MEMORY_KEEPER="0"):
            self.assertEqual(k.tick(self.now),"disabled")
        self.assertEqual(k.tick(self.now),"completed")
        self.assertEqual(k.tick(self.now),"already_done")

    def test_project(self):
        h=self.h
        a=h.turn(h.a,"Ho deciso di consegnare dossier quarzovia domani")
        b=h.turn(h.new,"Ho deciso di consegnare dossier quarzovia lunedì")
        k.review(now=self.now)
        with fx.db_connection() as c:
            doc=c.execute("SELECT document FROM memory_cards c JOIN memory_card_versions v ON v.card_id=c.id WHERE scope=%s",("project-"+str(h.p),)).fetchone()["document"]
        self.assertEqual(set(doc['source_runs']),{a,b})
        self.assertEqual((doc['state'],doc['assertion']),('draft','inference'))
        self.assertEqual(doc['title'],'Possibile revisione')
        k.review(now=self.now+timedelta(days=1))
        with fx.db_connection() as c:
            self.assertEqual(c.execute("select count(*) n from memory_cards where scope=%s",("project-"+str(h.p),)).fetchone()['n'],1)

    def test_private(self):
        h=self.h
        one,two=h.thread(None),h.thread(None)
        h.turn(one,"Potremmo comprare telescopio magenta")
        h.turn(two,"Domani comprare telescopio magenta")
        h.turn(one,"Domani comprare telescopio magenta",memory_excluded=True)
        h.turn(one,"Domani comprare telescopio magenta password")
        k.review(now=self.now)
        with fx.db_connection() as c:
            self.assertFalse(c.execute("select 1 from memory_cards where scope=%s",("thread-"+one,)).fetchone())
        h.turn(one,"Possiamo comprare telescopio magenta")
        k.review(now=self.now+timedelta(days=1))
        with fx.db_connection() as c:
            self.assertTrue(c.execute("select 1 from memory_cards where scope=%s",("thread-"+one,)).fetchone())
        with fx.bind_runtime("",two):
            self.assertNotIn("thread-"+one,fx.cm.scopes())
        with fx.bind_runtime("",one):
            self.assertIn("thread-"+one,fx.cm.scopes())

    def test_page(self):
        for _ in range(3):self.h.turn(self.h.a,"Messaggio unico")
        result=k.review(now=self.now,batch=1)
        self.assertEqual(result["scanned"],1)
        self.assertTrue(result["cursor"])
        self.assertNotEqual(result["cursor"],k.review(now=self.now+timedelta(days=1),batch=1)["cursor"])


    def test_decisions(self):
        h=self.h
        scope="project-"+str(h.p)
        import uuid
        for txt in ["Usare carta avana consegne ponente","Non usare carta avana consegne ponente"]:
            fx.lib.save_card(fx.lib.CardCreate(scope=scope,slug=str(uuid.uuid4()),title="Materiale",description="Test",
                              content=txt,kind="decision",state="approved"))
        k.review(now=self.now)
        k.review(now=self.now+timedelta(days=1))
        with fx.db_connection() as c:
            docs=c.execute("SELECT document FROM memory_cards c JOIN memory_card_versions v ON v.card_id=c.id WHERE scope=%s",(scope,)).fetchall()
        self.assertEqual(len(docs),3)
        draft,=[d["document"] for d in docs if d["document"]["state"]=="draft"]
        self.assertEqual(len(draft["relations"]),2)
        self.assertEqual(draft["assertion"],"inference")
