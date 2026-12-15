"""Cross the planner, scheduler, file store, engine, notifications and memory boundaries."""
import json
import os
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from uuid import UUID, uuid4

from core.domain import automation_drafts as drafts
from core.domain import automation_events as events
from core.domain import automation_language as language
from core.domain import automation_reminders as reminders
from core.domain import automation_runs as runs
from core.domain import automation_schedule as scheduler


class Pipeline(unittest.TestCase):
    def setUp(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store, self.root = path / "drafts", path / "runs"
        self.enterContext(patch.dict(os.environ, CORA_AUTOMATION_ROOT=str(self.store),
                                     CORA_AUTOMATION_RUNS_ROOT=str(self.root)))
        self.now = datetime.now(UTC).replace(hour=18, minute=0, second=0, microsecond=0)
        self.bindings = {}

    def tick(self):
        return scheduler.tick(self.now, bindings=self.bindings)

    def save(self):
        graph = language.propose("Ogni giorno alle 18 ricordami «Fine lavoro»", "personal", [])["draft"]
        graph["nodes"][0]["config"]["schedule"].update(enabled=True, mode="live")
        return drafts.save_draft(graph)["id"]

    def test_completed_slot_survives_loss_of_scheduler_index(self):
        key = self.save()
        with patch.object(reminders, "schedule", return_value=str(uuid4())) as send:
            run = runs.get_run(self.tick()[key]["run_id"])
            self.assertEqual(runs.process(run)["status"], "succeeded")
            scheduler._state_path().write_text("{")
            self.tick()
            self.assertEqual(len(runs.list_runs(key)), 1)
            self.assertEqual(self.tick(), {})
            send.assert_called_once()

    def test_one_unreadable_draft_does_not_stop_others(self):
        key = self.save()
        broken = self.store / (str(uuid4())+".json")
        broken.write_text("{")
        self.assertEqual(self.tick()[key]["outcome"], "queued")
        self.assertEqual(broken.read_text(), "{")

    def test_delivery_exception_identifies_the_node_and_does_not_leak_details(self):
        key = self.save()
        run = runs.get_run(self.tick()[key]["run_id"])
        with patch.object(reminders, "schedule", side_effect=OSError("private payload")):
            result = runs.process(run)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["nodes"]["result"]["status"], "failed")
        self.assertIn("Fine lavoro", result["error"])
        self.assertNotIn("private payload", json.dumps(result))
        self.assertEqual(self.tick(), {})

    def test_scheduled_inputs_are_frozen_across_edits_and_recovery(self):
        key = self.save()
        old = drafts.get_draft(key)
        old["nodes"][0]["config"]["recover"] = True
        drafts.save_draft(old, key, 1)
        run = runs.get_run(self.tick()[key]["run_id"])
        old["nodes"][-1]["label"] = "Nuovo testo"
        drafts.save_draft(old, key, 2)
        run["status"] = "running"
        runs._write(run)
        runs.recover_interrupted()
        with patch.object(reminders, "schedule", return_value=str(uuid4())) as send:
            result = runs.process(runs.get_run(run["id"]))
            self.assertEqual(result["draft_version"], 2)
            self.assertEqual(result["recoveries"], 1)
            self.assertEqual(send.call_args.args[2], "Fine lavoro")
            self.assertEqual(self.tick(), {})

    @unittest.skipUnless(os.getenv("CORA_RUNTIME_TEST_DATABASE_URL"), "Disposable PostgreSQL")
    def test_gmail_to_scoped_memory_and_push(self):
        from core.domain import automation_memory as archive
        from core.domain import context_memory, notifications
        from core.infra import database
        from core.tool_inventory import inventory

        self.assertEqual(database.DATABASE_URL, os.environ["CORA_RUNTIME_TEST_DATABASE_URL"])
        self.enterContext(patch.dict(os.environ, CORA_MEMORY_SCOPE="aziendale"))
        entries = inventory()["entries"]
        self.bindings = runs.bindings_from_inventory(entries)
        intent = language.Intent(avvio="mail.received", account="a", filtro_mail="preventivo",
                                 cliente=True, risultato="push", testo="Controlla la richiesta")
        with patch.object(language, "interpret", return_value=(intent, "fixture")):
            plan = language.propose("Avvertimi della richiesta", "business", entries)["draft"]
        device = uuid4()
        sender = f"cliente-{uuid4()}@example.invalid"
        plan["nodes"][0]["config"]["schedule"].update(enabled=True, mode="live")
        next(n for n in plan["nodes"] if n["id"] == "result")["config"]["device"] = str(device)
        plan["nodes"].append(dict(id="memo", kind="output", label="Richiesta", x=1100, y=400,
                                  config=dict(destination="memory", memoryScope="aziendale",
                                              memoryText="Controllare la richiesta di {{mail.sender}}")))
        plan["edges"].append(dict(id="proposal", source="cliente", target="memo"))
        key = drafts.save_draft(plan)["id"]
        self.now = datetime.now(UTC) + timedelta(seconds=10)
        message_ids = [str(uuid4()) for _ in range(3)]

        def cleanup():
            ids = [UUID(r["id"]) for r in runs.list_runs(key)]
            with database.db_connection() as conn:
                conn.execute("DELETE FROM automation_events WHERE event_type='mail.received' AND event_id=ANY(%s)",
                             ([a+":"+k for a, k in zip("baa", message_ids, strict=True)],))
                conn.execute("DELETE FROM app_notifications WHERE ref=ANY(%s::text[])", ([str(uid) for uid in ids],))
                conn.execute("DELETE FROM push_subscriptions WHERE id=%s", (device,))
                conn.execute("DELETE FROM automation_memory_reviews WHERE run_id=ANY(%s::uuid[])", (ids,))
                conn.execute("""DELETE FROM memory_cards WHERE id IN (SELECT card_id FROM memory_card_versions
                    WHERE document->>'source_automation'=ANY(%s::text[]))""", ([str(uid) for uid in ids],))
        self.addCleanup(cleanup)
        with database.db_connection() as conn:
            conn.execute("INSERT INTO push_subscriptions(id,endpoint,p256dh,auth) VALUES (%s,%s,'fake','fake')",
                         (device, "https://example.invalid/"+str(device)))
            for index, (account, mid) in enumerate(zip("baa", message_ids, strict=True)):
                events.publish(conn, "mail.received", account+":"+mid, self.now-timedelta(seconds=4-index),
                               {"account": account, "message_id": mid})

        def detail(account, mid):
            self.assertEqual(account, "a")
            return {"sender": sender, "subject": "Saluti" if mid == message_ids[1] else "PREVENTIVO",
                    "body": "contenuto privato di test"}

        with patch("core.domain.mail.detail", side_effect=detail), patch.object(notifications, "send_one", return_value=True) as send:
            first = runs.process(runs.get_run(self.tick()[key]["run_id"]))
            self.assertEqual(first["nodes"]["skip"]["status"], "done", first.get("error"))
            self.assertFalse(archive.evidence(first["id"])["proposals"])
            self.assertFalse(archive.evidence(first["id"])["deliveries"])
            result = runs.process(runs.get_run(self.tick()[key]["run_id"]))
            self.assertEqual(result["status"], "succeeded", result.get("error"))
            self.assertEqual(result["nodes"]["cliente"]["result"]["status"], "no_visible_match")
            self.assertNotIn("contenuto privato", json.dumps(result))
            scheduler._state_path().unlink()
            self.assertEqual(self.tick(), {})
            self.assertEqual(len(runs.list_runs(key)), 2)
            reminders.deliver_due(self.now)
            reminders.deliver_due(self.now+timedelta(seconds=30))
            calls = [call for call in send.call_args_list if call.args[0]["id"] == device]
            self.assertEqual(len(calls), 1)
            self.assertNotIn(sender, json.dumps(calls[0].args[1]))
        evidence = archive.evidence(result["id"])
        self.assertEqual(evidence["report"]["delivery_states"], {"accepted": 1})
        self.assertFalse(context_memory.sender_cards(sender)["cards"])
        proposal, = evidence["proposals"]
        card = archive.review(result["id"], "memo", proposal["fingerprint"], True)
        self.assertEqual(context_memory.sender_cards(sender)["cards"][0]["id"], card["card_id"])
        with patch.dict(os.environ, CORA_MEMORY_SCOPE="personale"):
            self.assertFalse(context_memory.sender_cards(sender)["cards"])
