import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from core.domain import mail
from core.domain import mail_summary_jobs as jobs


class MailSummaryJobsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = patch.object(mail, "directory", return_value=Path(self.tmp.name))
        self.dir.start()
        jobs._PENDING = None
        self.assertTrue(jobs._acquire_runner_lock())

    def tearDown(self):
        jobs._PENDING = None
        jobs._release_runner_lock()
        self.dir.stop()
        self.tmp.cleanup()

    def test_enqueue_is_not_duplicated_and_job_result_is_stored(self):
        self.assertTrue(jobs.enqueue("all", "yesterday")["accepted"])
        self.assertEqual(jobs.enqueue("a", "inbox")["reason"], "queued")
        job = jobs._take_pending()
        with patch.object(mail, "summarize", return_value={"status": "ready", "summary": "Fatto", "messages": [{}], "errors": {}}), \
                patch.object(jobs, "_notify") as notify:
            jobs.run_job(job)
        stored = jobs.latest()["job"]
        self.assertEqual((stored["status"], stored["summary"], stored["trigger"]), ("ready", "Fatto", "manual"))
        self.assertIsNotNone(stored["finished_at"])
        notify.assert_called_once()

    def test_night_is_separate_and_dispatches_once_after_eight(self):
        start = datetime(2026,12,15,3,5,tzinfo=mail.ROME)
        with (patch.object(jobs, "_now",return_value=start),
              patch.object(mail,"summarize",return_value={"status":"ready","summary":"Notte","errors":{}}),
              patch.object(jobs,"_notify") as immediate,
              patch("core.domain.automation_reminders.schedule",return_value="saved") as queue):
            jobs.run_job({"selection":"all","scope":"yesterday","trigger":"nightly"})
            immediate.assert_not_called()
            jobs._write(jobs._latest_path(), {"summary":"Manuale"})
            self.assertEqual(jobs.latest()["morning"]["summary"], "Notte")
            jobs.set_morning_target("inbox")
            self.assertEqual(jobs.latest()["target"], "inbox")
            jobs.queue_morning(start.replace(hour=7,minute=59))
            queue.assert_not_called()
            jobs.queue_morning(start.replace(hour=8,minute=0))
            jobs.queue_morning(start.replace(hour=8,minute=2))
            queue.assert_called_once()
            self.assertTrue(queue.call_args.kwargs["inbox_only"])
            self.assertNotIn("Notte",str(queue.call_args))

    def test_failure_keeps_only_error_class(self):
        with patch.object(mail, "summarize", side_effect=RuntimeError("secret token xyz")):
            record = jobs.run_job({"selection": "all", "scope": "inbox", "trigger": "manual"})
        self.assertEqual(record["status"], "failed")
        self.assertNotIn("secret", record["notice"])

    def test_invalid_account_rejected(self):
        with self.assertRaises(ValueError):
            jobs.enqueue("z", "inbox")

    def test_nightly_due_once_per_day_after_time(self):
        with patch.dict("os.environ", {"CORA_MAIL_SUMMARY_TIME": "03:00"}):
            self.assertFalse(jobs._nightly_due(datetime(2026, 11, 16, 2, 59, tzinfo=mail.ROME)))
            self.assertTrue(jobs._nightly_due(datetime(2026, 11, 16, 3, 0, tzinfo=mail.ROME)))
            jobs._write(jobs._nightly_path(), {"day": "2026-11-16"})
            self.assertFalse(jobs._nightly_due(datetime(2026, 11, 16, 9, 0, tzinfo=mail.ROME)))
            self.assertTrue(jobs._nightly_due(datetime(2026, 11, 17, 3, 5, tzinfo=mail.ROME)))

    def test_nightly_only_between_three_and_four(self):
        with patch.dict("os.environ", {"CORA_MAIL_SUMMARY_TIME": "03:00", "CORA_MAIL_SUMMARY_WINDOW_HOURS": "1"}):
            self.assertTrue(jobs._nightly_due(datetime(2026, 11, 16, 3, 59, tzinfo=mail.ROME)))
            self.assertFalse(jobs._nightly_due(datetime(2026, 11, 16, 4, 0, tzinfo=mail.ROME)))

    def test_partial_summary_does_not_notify_or_mark_night_done(self):
        with patch.object(mail, "summarize", return_value={"status": "partial", "summary": "Parziale", "messages": [{}], "errors": {"b": "offline"}}), \
                patch.object(jobs, "_notify") as notify:
            jobs.run_job({"selection": "all", "scope": "yesterday", "trigger": "nightly"})
        self.assertIsNone(jobs._read(jobs._nightly_path()))
        notify.assert_not_called()

    def test_nightly_not_started_by_daytime_restart(self):
        with patch.dict("os.environ", {"CORA_MAIL_SUMMARY_TIME": "03:00", "CORA_MAIL_SUMMARY_WINDOW_HOURS": "1"}):
            self.assertTrue(jobs._nightly_due(datetime(2026, 11, 16, 3, 59, tzinfo=mail.ROME)))
            self.assertFalse(jobs._nightly_due(datetime(2026, 11, 16, 4, 0, tzinfo=mail.ROME)))
            self.assertFalse(jobs._nightly_due(datetime(2026, 11, 16, 22, 46, tzinfo=mail.ROME)))

    def test_second_process_cannot_run_or_recover_jobs(self):
        jobs._write(jobs._latest_path(), {"status": "running", "selection": "all", "scope": "yesterday"})
        held, jobs._RUNNER_LOCK = jobs._RUNNER_LOCK, None
        try:
            # Same lock file opened again behaves like the verification process in the container.
            self.assertFalse(jobs._acquire_runner_lock())
            jobs.start()
            self.assertIsNone(jobs._THREAD if jobs._THREAD and jobs._THREAD.is_alive() else None)
            self.assertEqual(jobs.latest()["job"]["status"], "running")
            with self.assertRaises(ValueError):
                jobs.enqueue("all", "inbox")
        finally:
            jobs._RUNNER_LOCK = held

    def test_interrupted_running_job_is_marked_failed(self):
        jobs._write(jobs._latest_path(), {"status": "running", "selection": "all", "scope": "inbox"})
        jobs._recover_interrupted()
        self.assertEqual(jobs.latest()["job"]["status"], "failed")


if __name__ == "__main__":
    unittest.main()
