"""Nightly digest handoff and crash recovery with a disposable database and fake transport."""

import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from core.domain import automation_reminders as reminders
from core.domain import mail, notifications
from core.domain import mail_summary_jobs as jobs
from core.infra import database


@unittest.skipUnless(os.getenv("CORA_RUNTIME_TEST_DATABASE_URL"), "Requires disposable PostgreSQL")
class MorningDelivery(unittest.TestCase):
    def setUp(self):
        self.assertEqual(database.DATABASE_URL, os.environ["CORA_RUNTIME_TEST_DATABASE_URL"])
        self.assertEqual(database.DATABASE_URL, os.environ["CORA_DATABASE_URL"])
        self.addCleanup(database.close_pool)
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, CORA_GMAIL_STATE_DIR=root))
        self.marker = Path(root) / "transport"
        self.devices = [uuid4(), uuid4()]
        with database.db_connection() as conn:
            for uid in self.devices:
                conn.execute(
                    "INSERT INTO push_subscriptions(id,endpoint,p256dh,auth) VALUES (%s,%s,'fake','fake')",
                    (uid, "https://example.invalid/" + str(uid)),
                )
        self.addCleanup(self.cleanup_devices)
        jobs.set_morning_target(str(self.devices[0]))

    def cleanup_devices(self):
        with database.db_connection() as conn:
            conn.execute("DELETE FROM app_notifications WHERE push_target=ANY(%s)", (self.devices,))
            conn.execute("DELETE FROM push_subscriptions WHERE id=ANY(%s)", (self.devices,))

    def prepare(self, day):
        start = datetime(2001, 1, day, 3, 5, tzinfo=mail.ROME)
        with (
            patch.object(jobs, "_now", return_value=start),
            patch.object(mail, "summarize", return_value={"status": "ready", "summary": "Private fixture"}),
        ):
            jobs.run_job({"selection": "all", "scope": "yesterday", "trigger": "nightly"})
        due = start.replace(hour=8, minute=0)
        self.assertEqual(jobs.morning()["delivery_at"], due.isoformat())
        jobs.queue_morning(due - timedelta(seconds=1))
        self.assertNotIn("notification_id", jobs.morning())
        return due

    def crash(self, code):
        child = (
            """
import os,sys
from pathlib import Path
from datetime import datetime
from core.domain import automation_reminders as reminders, mail_summary_jobs as jobs, notifications
due = datetime.fromisoformat(jobs.morning()["delivery_at"])
"""
            + code
        )
        proc = subprocess.run([sys.executable, "-c", child, str(self.marker)], timeout=45, check=False)
        self.assertEqual(proc.returncode, 73)

    def verify(self, due, attempts):
        with database.db_connection() as conn:
            rows = conn.execute(
                """SELECT n.id,n.ref,n.created_at,n.pushed_at,a.device_id,a.state,a.attempts
                FROM app_notifications n LEFT JOIN automation_push_attempts a ON a.notification_id=n.id
                WHERE n.kind='digest' AND n.ref=%s""",
                ("mail-" + due.date().isoformat(),),
            ).fetchall()
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(str(row["id"]), jobs.morning()["notification_id"])
        self.assertEqual(row["created_at"], due)
        self.assertEqual(row["device_id"], self.devices[0])
        self.assertEqual((row["state"], row["attempts"]), ("accepted", attempts))
        self.assertIsNotNone(row["pushed_at"])

    def test_committed_digest_without_file_receipt(self):
        due = self.prepare(9)
        self.crash("""
def stop_before_receipt(*args):
    os._exit(73)
jobs._write = stop_before_receipt
jobs.queue_morning(due)
""")
        self.assertNotIn("notification_id", jobs.morning())
        with database.db_connection() as conn:
            receipt = conn.execute(
                "SELECT id FROM app_notifications WHERE push_target=%s", (self.devices[0],)
            ).fetchone()
        self.assertIsNotNone(receipt)
        with patch.object(notifications, "send_one", return_value=True) as send:
            for now in (due, due + timedelta(minutes=4)):
                jobs.queue_morning(now)
                reminders.deliver_due(now)
            send.assert_called_once()
            self.assertNotIn("Private fixture", str(send.call_args))
        self.assertEqual(str(receipt["id"]), jobs.morning()["notification_id"])
        self.verify(due, 1)

    def test_transport_return_lost_retries_same_tag_after_lease(self):
        due = self.prepare(10)
        jobs.queue_morning(due)
        self.crash("""
def transport(device,payload,ttl):
    Path(sys.argv[1]).write_text(str(device["id"])+" "+payload["tag"])
    os._exit(73)
notifications.send_one = transport
reminders.deliver_due(due)
""")
        with patch.object(notifications, "send_one", return_value=True) as retry:
            reminders.deliver_due(due + timedelta(seconds=179))
            retry.assert_not_called()
            reminders.deliver_due(due + timedelta(minutes=3))
            reminders.deliver_due(due + timedelta(minutes=7))
            retry.assert_called_once()
            device, payload = retry.call_args.args
            self.assertEqual(self.marker.read_text(), str(device["id"]) + " " + payload["tag"])
        self.verify(due, 2)
