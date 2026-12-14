import os
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

from core.domain import automation_drafts as drafts
from core.domain import automation_events as events
from core.domain import automation_inbox as inbox
from core.domain import automation_runs as runs
from core.domain import automation_schedule as scheduler


def flow(event, source=None, mode="live", **extra):
    config = dict(schedule=dict(time="08:00", enabled=True, mode=mode, event=event, source=source), **extra)
    return dict(title="Prova",nodes=[dict(id="start",kind="trigger",label="Avvio",x=0,y=0,config=config),
                dict(id="end",kind="output",label="Risultato",x=240,y=0,config={})],
                edges=[dict(id="edge",source="start",target="end")])


class EventTests(unittest.TestCase):
    def setUp(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store, self.root = path/"drafts", path/"runs"
        self.now = datetime.now(UTC)+timedelta(seconds=30)

    def save(self,*args,**kwargs):
        return drafts.save_draft(flow(*args,**kwargs),root=self.store)["id"]

    def tick(self):
        return scheduler.tick(self.now, bindings={}, draft_root=self.store, run_root=self.root)

    def finish(self,ident):
        return runs.process(runs.get_run(ident,self.root),self.root)

    def test_receipt_survives_restart_and_waiting_preserves_second(self):
        ident = self.save("attachment.added")
        rows = [dict(id=str(n),at=self.now-timedelta(seconds=n)) for n in [1,2,70]]
        with patch.object(events,"rows_for",return_value=rows):
            first = self.tick()[ident]["run_id"]
            self.assertEqual(self.tick()[ident]["outcome"],"waiting")
            self.assertEqual(self.finish(first)["input"]["event"]["id"],"2")
            scheduler._state_path(self.root).unlink()
            second = self.tick()[ident]["run_id"]
            self.assertNotEqual(first,second)
            self.assertEqual(self.finish(second)["input"]["event"]["id"],"1")
            self.assertEqual(self.tick(),{})
            self.assertEqual(len(runs.list_runs(ident,self.root)),2)

    def test_chain_does_not_loop_and_no_dry_run_to_live(self):
        a = self.save("flow.succeeded",str(uuid4()))
        b = self.save("flow.succeeded",a)
        drafts.save_draft(flow("flow.succeeded",b),a,1,self.store)
        with self.assertRaises(ValueError):
            drafts.save_draft(flow("flow.succeeded",a),a,2,self.store)
        def run(mode):
            return self.finish(runs.create_run(a,2,mode,{}, {},self.root,self.store)["id"])
        run("dry_run")
        self.assertEqual(self.tick(),{})
        run("live")
        child = self.finish(self.tick()[b]["run_id"])
        self.assertEqual(child["chain"],[a,b])
        self.assertEqual(self.tick(),{})

    def test_chain_limit_and_scope(self):
        source = str(uuid4())
        self.save("flow.failed",source)
        rows = [dict(id="1",at=self.now,source=source,chain=["x"]*events.MAX_DEPTH),
                dict(id="2",at=self.now,source=str(uuid4()))]
        with patch.object(events,"rows_for",return_value=rows):
            self.assertEqual(self.tick(),{})

    def test_blocked_task_does_not_hold_queue_and_timeout(self):
        high = self.save("gpu.available",priority="high",resource="gpu")
        low = self.save("gpu.available",priority="low")
        with patch.object(events,"rows_for",return_value=[dict(id="1",at=self.now)]) as fetch:
            started = self.tick()
            fetch.assert_called_once()
        with patch("core.server_samples.latest",return_value=None):
            self.assertEqual(runs._next_queued(self.root)["id"],started[low]["run_id"])
            self.finish(started[low]["run_id"])
            record = runs.get_run(started[high]["run_id"],self.root)
            self.assertIn("scadute",record["wait_reason"])
        with patch("core.server_samples.latest",return_value=dict(devices=[dict(freeMiB=7000,percent=4)],ramPercent=20)):
            self.assertEqual(runs._next_queued(self.root)["id"],record["id"])
        record["expires_at"]=(datetime.now(UTC)-timedelta(seconds=1)).isoformat()
        runs._write(record,self.root)
        self.assertIsNone(runs._next_queued(self.root))
        self.assertEqual(runs.get_run(record["id"],self.root)["status"],"failed")

    def test_hardware_edges_require_stability(self):
        def samples(states):
            return [dict(at=self.now+timedelta(seconds=10*i),data=dict(ollama=v,devices=[
                dict(freeMiB=6000,percent=3 if v else 80)])) for i,v in enumerate(states)]
        for kind in ("gpu.available","ollama.up"):
            self.assertEqual(events._changes(samples([True,True,False,True]),kind),[])
            self.assertEqual(len(events._changes(samples([False,True,True,True]),kind)),1)
            rows=samples([False,True,True])
            rows[-1]["at"]+=timedelta(seconds=60)
            self.assertEqual(events._changes(rows,kind),[])

    def test_gmail_metadata_only_and_account_filter(self):
        api=Mock()
        api.list.return_value.execute.return_value={"messages":[{"id":"known"},{"id":"new"}]}
        api.get.return_value.execute.return_value={"internalDate":str(int(self.now.timestamp()*1000))}
        pending=inbox.collect(api,self.now-timedelta(seconds=1),{"known"})
        self.assertEqual([x[0] for x in pending],["new"])
        api.get.assert_called_once_with(userId="me",id="new",format="metadata",fields="internalDate")
        data=flow("mail.received")
        data["nodes"][0]["config"]["schedule"]["account"]="a"
        draft=drafts.save_draft(data,root=self.store)
        with patch.object(drafts,"draft_root",return_value=self.store):
            self.assertEqual(list(inbox.subscriptions(self.now)),["a"])
        rows=[dict(id=k,at=self.now,details={"account":k}) for k in ["b","a"]]
        with patch.object(events,"rows_for",return_value=rows):
            run=self.finish(self.tick()[draft["id"]]["run_id"])
            self.assertEqual(run["input"]["event"]["account"],"a")

    def test_bad_source_does_not_stop_others(self):
        self.save("server.alert")
        good=self.save("audio.added")
        def fetch(kind,*args):
            if kind=="server.alert":
                raise OSError("private")
            return [{"id":"sound","at":self.now}]
        with patch.object(events,"rows_for",side_effect=fetch):
            result=self.tick()
            self.assertEqual(result[good]["outcome"],"queued")
            self.assertNotIn("private",str(result))


@unittest.skipUnless(os.getenv("CORA_RUNTIME_TEST_DATABASE_URL"), "Disposable PostgreSQL")
class EventDatabaseTests(unittest.TestCase):
    def test_sources_and_idempotency(self):
        from core.infra import database, run_lifecycle
        self.assertEqual(database.DATABASE_URL,os.environ["CORA_RUNTIME_TEST_DATABASE_URL"])
        ident, cid = uuid4(),uuid4()
        start = datetime.now(UTC)-timedelta(seconds=30)
        def clean():
            with database.db_connection() as conn:
                conn.execute("DELETE FROM automation_events WHERE event_id=%s",(str(ident),))
                conn.execute("DELETE FROM domain_events WHERE root_run_id=%s",(ident,))
                conn.execute("DELETE FROM runtime_runs WHERE id=%s",(ident,))
                conn.execute("DELETE FROM conversations WHERE id=%s",(cid,))
        self.addCleanup(clean)
        with database.db_connection() as conn:
            conn.execute("INSERT INTO conversations (id) VALUES (%s)",(cid,))
            for _ in range(2):
                events.publish(conn,"library.added",str(ident),start,{"path":"test.txt"})
        run_lifecycle.create_run(run_id=str(ident),thread_id=str(cid))
        run_lifecycle.transition_run(str(ident),"running")
        run_lifecycle.transition_run(str(ident),"completed")
        found={k:events.rows_for(k,start,datetime.now(UTC)+timedelta(seconds=30),None)
               for k in events.STREAMS if k not in events.CHAINS}
        self.assertEqual(sum(r["id"]==str(ident) for r in found["library.added"]),1)
        self.assertIn(ident,[r["id"] for r in found["chat.completed"]])
        self.assertNotIn(ident,[r["id"] for r in found["chat.failed"]])
