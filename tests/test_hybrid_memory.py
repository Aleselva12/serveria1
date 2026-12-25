import os
import unittest
from uuid import uuid4

from psycopg.types.json import Jsonb

from core.domain import context_memory as cm
from core.domain import memory_library as lib
from core.domain.conversation_projects import create_project
from core.domain.episodes import create_episode
from core.domain.hybrid_memory import consolidate
from core.domain.memory import save_memory, search_memories
from core.infra.database import db_connection
from core.infra.run_lifecycle import create_run, transition_run
from core.runtime_context import bind_runtime


@unittest.skipUnless(os.getenv("CORA_RUNTIME_TEST_DATABASE_URL") and
                     os.getenv("CORA_RUNTIME_TEST_DATABASE_URL")==os.getenv("CORA_DATABASE_URL"),
                     "requires isolated database")
class Hybrid(unittest.TestCase):
    def setUp(self):
        self.p = create_project(str(uuid4()))["id"]
        self.a = self.thread(self.p)
        self.b = self.thread(create_project(str(uuid4()))["id"])
        self.new = self.thread(self.p)

    def thread(self, project):
        tid = str(uuid4())
        with db_connection() as c:
            c.execute("INSERT INTO conversations (id,project_id) VALUES (%s,%s)",(tid,project))
        return tid

    def turn(self, tid, text, **kw):
        rid = str(create_run(thread_id=tid)["id"])
        for state in ("running","completed"):
            transition_run(rid,state)
        with db_connection() as c:
            c.execute("""INSERT INTO messages (id,conversation_id,role,content,metadata)
                         VALUES (%s,%s,'user',%s,%s)""",(uuid4(),tid,text,Jsonb(dict(
                         run_id=rid,source="chat_api",display_content=text,attachments=[],**kw))))
        return rid

    def test_scope_and_revision(self):
        old = self.turn(self.a,"Faro consegna martedì")
        other = self.turn(self.b,"Faro consegna corallo")
        now = self.turn(self.a,"Faro consegna giovedì codice esagonale")
        create_episode(title="Nota",summary="Faro consegna giovedì",conversation_id=self.a,metadata={"run_id":now})
        create_episode(title="Nota",summary="Faro consegna martedì",conversation_id=self.a,metadata={"run_id":old})
        with bind_runtime("",self.new):
            def card(source,body,relations=()):
                return lib.save_card(lib.CardCreate(scope=cm.scopes()[-1],slug=source,title="Faro",
                    description="Piano",kind="decision",content=body,state="approved",
                    source_runs=[source],relations=list(relations)))
            first = card(old,"Faro consegna martedì")
            card(now,"Faro consegna giovedì",[dict(kind="supersedes",target_id=first["id"])])
            found = str(cm.search("Ricordi la consegna di Faro?"))
            self.assertIn("giovedì",found)
            for unwanted in ("martedì","corallo"):
                self.assertNotIn(unwanted,found)
            for ref in ("run:"+old,"run:"+other,"card:"+str(first["id"])):
                self.assertEqual(cm.open_reference(ref)["status"],"unavailable")
            self.assertIn("esagonale",str(cm.search("esagonale")))
            self.assertIn("esagonale",cm.open_reference("run:"+now)["text"])
            self.assertIn("martedì",lib.get_card(first["id"])["document"]["content"])

    def test_review(self):
        rid = self.turn(self.a,"Ho deciso di usare Btrfs per archivio")
        self.assertEqual(consolidate(rid)["document"]["state"],"approved")
        self.assertIsNone(consolidate(rid))
        for txt in ("Ho deciso di usare EXT4 per archivio","Forse proviamo il volume secondario"):
            self.assertEqual(consolidate(self.turn(self.a,txt))["document"]["state"],"draft")
        with bind_runtime("",self.new):
            self.assertNotIn("EXT4",str(cm.search("archivio",cards_only=True)))

    def test_reflection(self):
        one = self.turn(self.a,"Il ripristino archivio richiede spazio")
        two = self.turn(self.new,"Preparare ripristino archivio su disco")
        doc = consolidate(two)["document"]
        self.assertEqual(set(doc["source_runs"]),{one,two})
        self.assertEqual((doc["state"],doc["assertion"]),("draft","inference"))
        with bind_runtime("",self.new):
            self.assertIn("pending_review",str(cm.search("ripristino archivio")))
        with db_connection() as c:
            self.assertTrue(c.execute("SELECT FROM app_notifications WHERE source='memory' AND kind='review'").fetchall())

    def test_no_project(self):
        a,b = self.thread(None), self.thread(None)
        rid = self.turn(a,"Faro consegna giallo")
        self.assertIsNone(consolidate(rid))
        with bind_runtime("",b):
            self.assertFalse(cm.search("giallo"))
        with bind_runtime("",a):
            self.assertTrue(cm.search("giallo"))

    def test_skip(self):
        for text in ("Ricorda che password segreta","Senza memoria, ho deciso di provare","Preferisco token brevi"):
            self.assertIsNone(consolidate(self.turn(self.a,text)))
        rid = self.turn(self.a,"Preferisco mirabolante",memory_excluded=True)
        self.assertIsNone(consolidate(rid))
        with bind_runtime("",self.new):
            self.assertFalse(cm.search("mirabolante"))

    def test_notes(self):
        key = str(uuid4())
        save_memory(memory_type="note",key=key,content="Scarlatto",thread_id=self.b)
        with bind_runtime("",self.new):
            self.assertFalse(search_memories(key,thread_id=self.new))
            self.assertFalse(cm.search("Scarlatto"))
        with bind_runtime("",self.b):
            self.assertTrue(search_memories(key,thread_id=self.b))

    def test_resume(self):
        from langchain_core.messages import HumanMessage

        import graph
        self.turn(self.a,"Faro consegna giovedì")
        with bind_runtime("",self.new):
            def run(text):
                return graph.prepare_turn({"messages":[HumanMessage(content=text)]})
            state = run("Dove eravamo rimasti?")
            self.assertIn("giovedì",state["memory_context"]+state["recall_block"])
            self.assertNotIn("recall_memory_tool",run("Senza memoria, dove eravamo rimasti?")["selected_tool_names"])

    def test_runtime(self):
        from core.domain.chat_store import save_message
        from core.runtime import Runtime
        def execute(run):
            msg = "Preferisco esportare in formato SVG"
            save_message(conversation_id=self.a,role="user",content=msg,refresh_transcript_now=False,
                metadata=dict(run_id=run.id,source="chat_api",display_content=msg,attachments=[]))
            return {"response":"OK"}
        run = Runtime().submit(self.a,execute)
        self.assertTrue(run.done.wait(10))
        self.assertEqual(run.status,"completed")
        with bind_runtime("",self.new):
            items = cm.search("formato SVG",cards_only=True)
            self.assertTrue(items)
            self.assertIn("run:"+run.id,cm.open_reference(items[0]["ref"])["sources"])

    def test_backup_question(self):
        self.turn(self.a,"Terminata la conversione RAID")
        doc = consolidate(self.turn(self.new,"Il backup è cifrato"))["document"]
        self.assertEqual(doc["state"],"draft")
        self.assertIn("ripristino",doc["content"])

    def test_archived(self):
        source = self.turn(self.a,"Forse proviamo il formato arancione")
        card = consolidate(source)
        lib.save_card(lib.CardEdit(**{**card["document"],"state":"archived"},expected_version=1),card["id"])
        with bind_runtime("",self.new):
            self.assertFalse(cm.search("arancione"))
        self.assertIsNone(consolidate(source))
