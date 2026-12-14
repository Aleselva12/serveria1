import os
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

from core.domain import automation_drafts as drafts
from core.domain import automation_reminders as reminders
from core.domain import automation_runs as runs
from core.domain import automation_schedule as scheduler

ROME = ZoneInfo("Europe/Rome")


def graph(**options):
    return {"title":"Prova", "nodes":[
        dict(id="start", label="Avvio", kind="trigger", x=1, y=1, config=options),
        dict(id="end", label="Fine", kind="output", x=250, y=1, config={"destination":"push"})],
        "edges":[dict(id="link", source="start", target="end")]}


class Schedules(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.root, self.store = Path(temp)/"runs", Path(temp)/"drafts"

    def test_dst_catchup(self):
        rule = scheduler.schedule_of(graph(schedule=dict(enabled=True, time="02:30", catchup=30)))
        self.assertEqual(scheduler.due_slot(rule, datetime(2026,3,29,3,32,tzinfo=ROME)), "2026-03-29 02:30")
        self.assertIsNone(scheduler.due_slot(rule, datetime(2026,10,25,2,32,tzinfo=ROME,fold=1)))
        self.assertTrue(scheduler.due_slot(rule, datetime(2026,10,25,2,55,tzinfo=ROME)))
        self.assertTrue(scheduler.schedule_problems({"schedule":dict(time="08:00",catchup=0)}))

    def test_recovery_priority_output_and_duplicate(self):
        options = dict(schedule=dict(time="08:00", enabled=True), recover=True, area="business")
        def enqueue(priority, mode):
            d = drafts.save_draft(graph(priority=priority, **options), root=self.store)
            return runs.create_run(d["id"], 1, mode, {}, {}, self.root, self.store)
        low = enqueue("low","dry_run")
        high = enqueue("high","live")
        self.assertEqual(runs._next_queued(self.root)["id"],high["id"])
        self.assertEqual(drafts.list_drafts(self.store)[0]["area"], "business")
        clone = drafts.duplicate_draft(high["draft_id"],root=self.store)
        self.assertIsNone(scheduler.schedule_of(clone))
        high.update(status="running")
        runs._write(high,self.root)
        runs.recover_interrupted(self.root)
        high = runs.get_run(high["id"],self.root)
        self.assertEqual(high["status"],"queued")
        with patch.object(reminders,"schedule",return_value="test") as save:
            runs.process(low,self.root)
            save.assert_not_called()
            self.assertEqual(runs.process(high,self.root)["nodes"]["end"]["notification_id"],"test")
            save.assert_called_once()

    def test_event_once_and_no_replay_after_edit(self):
        draft = drafts.save_draft(graph(schedule=dict(enabled=True,time="08:00",event="mail.ready")),root=self.store)
        now = datetime.now(UTC)+timedelta(seconds=5)
        item = {"status":"ready","day":now.date().isoformat(),"finished_at":now.isoformat()}
        with patch("core.domain.mail_summary_jobs.morning",return_value=item):
            def tick():
                return scheduler.tick(now,bindings={},draft_root=self.store,run_root=self.root)
            result = tick()[draft["id"]]
            self.assertEqual(runs.get_run(result["run_id"],self.root)["origin"], "event")
            self.assertEqual(tick(),{})
            item["finished_at"] = (now-timedelta(seconds=10)).isoformat()
            self.assertIsNone(scheduler.due_slot(scheduler.schedule_of(draft),now))


@unittest.skipUnless(os.getenv("CORA_RUNTIME_TEST_DATABASE_URL"), "Disposable PostgreSQL")
class Dispatch(unittest.TestCase):
    def test_delivery_retry_expiry_and_targeting(self):
        from core.domain import notifications
        from core.infra import database

        self.assertEqual(database.DATABASE_URL,os.environ["CORA_RUNTIME_TEST_DATABASE_URL"])
        ids = [uuid4(),uuid4()]
        ref = str(uuid4())
        now = datetime.now(UTC)
        def cleanup():
            with database.db_connection() as conn:
                conn.execute("DELETE FROM app_notifications WHERE ref=%s",(ref,))
                conn.execute("DELETE FROM push_subscriptions WHERE id=ANY(%s)",(ids,))
        self.addCleanup(cleanup)
        with database.db_connection() as conn:
            for uid in ids:
                conn.execute("INSERT INTO push_subscriptions(id,endpoint,p256dh,auth) VALUES (%s,%s,'fake','fake')",
                             (uid,"https://example.invalid/"+str(uid)))
        def queue(key,target=None):
            return reminders.schedule({"id":ref},"node","Prova",now,key=ref+key,target=target)
        def status(uid):
            with database.db_connection() as conn:
                return conn.execute("SELECT push_state,pushed_at FROM app_notifications WHERE id=%s",(uid,)).fetchone()
        sent = []
        def send(device,payload,ttl):
            sent.append(device["id"])
            return device["id"]!=ids[1] or sent.count(ids[1])>1
        with patch.object(notifications,"send_one",side_effect=send):
            uid=queue("all")
            self.assertEqual(uid,queue("all"))
            reminders.deliver_due(now-timedelta(seconds=1))
            self.assertNotIn(ids[0],sent)
            reminders.deliver_due(now)
            self.assertIsNone(status(uid)["pushed_at"])
            reminders.deliver_due(now+timedelta(minutes=1))
            self.assertEqual(status(uid)["push_state"],"accepted")
            self.assertEqual(sent.count(ids[0]),1)
            self.assertEqual(sent.count(ids[1]),2)
            only=queue("one",str(ids[0]))
            missing=queue("missing",str(uuid4()))
            reminders.deliver_due(now+timedelta(minutes=2))
            self.assertEqual(status(only)["push_state"],"accepted")
            self.assertEqual(sent.count(ids[1]),2)
            self.assertEqual(status(missing)["push_state"],"waiting")
            reminders.deliver_due(now+timedelta(hours=2))
            self.assertEqual(status(missing)["push_state"],"expired")
            self.assertIsNone(status(missing)["pushed_at"])

