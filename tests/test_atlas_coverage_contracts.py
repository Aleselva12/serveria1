"""Functional contracts for Roadmap nodes exercised without production data."""
import asyncio
import json
import threading
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import uuid4

from fastapi import HTTPException


class ChatRouteTests(unittest.TestCase):
    def test_request_queues_the_same_thread_and_returns_the_run_id(self):
        from api import ChatRequest, start_chat

        thread = uuid4()
        run = {"id": str(uuid4()), "thread_id": str(thread), "status": "queued"}
        with patch("api.runtime.submit") as submit:
            submit.return_value.snapshot.return_value = run
            result = start_chat(ChatRequest(message="richiesta di prova", thread_id=thread))
        self.assertEqual(result, run)
        self.assertEqual(submit.call_args.args[0], str(thread))
        self.assertTrue(callable(submit.call_args.args[1]))
        self.assertTrue(submit.call_args.kwargs["graph_version"])

    def test_runtime_unavailable_has_a_distinct_http_error(self):
        from api import ChatRequest, start_chat

        with patch("api.runtime.submit", side_effect=RuntimeError("dettaglio interno")):
            with self.assertRaises(HTTPException) as error:
                start_chat(ChatRequest(message="richiesta di prova"))
        self.assertEqual(error.exception.status_code, 503)
        self.assertIn("Runtime non disponibile", error.exception.detail)
        self.assertNotIn("dettaglio interno", error.exception.detail)

    def test_saved_result_can_be_read_as_sse_without_a_live_worker(self):
        from core.api.runtime_api import events

        created = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
        run = {
            "id": uuid4(), "thread_id": str(uuid4()), "status": "completed",
            "result": {"response": "risposta campione"}, "error_type": None,
            "created_at": created, "finished_at": created + timedelta(milliseconds=250),
            "metadata": {"metrics": {"tokens": 5}}, "approval_ids": [],
            "kind": "chat", "target": "supervisor", "parent_run_id": None,
            "cancel_requested": False, "stop_reason": None, "revision": 3,
        }
        with (
            patch("core.api.runtime_api.runtime.get", return_value=None),
            patch("core.infra.run_lifecycle.get_run", return_value=run) as load,
        ):
            async def read_stream():
                response = await events(str(run["id"]), None, after=0)
                self.assertEqual(response.media_type, "text/event-stream")
                return [chunk async for chunk in response.body_iterator]

            chunks = asyncio.run(read_stream())
        load.assert_called_once_with(str(run["id"]))
        self.assertEqual(len(chunks), 1)
        self.assertTrue(chunks[0].startswith("event: result\ndata: "))
        result = json.loads(chunks[0].split("data: ", 1)[1])
        self.assertEqual(result["id"], str(run["id"]))
        self.assertEqual(result["result"], run["result"])
        self.assertEqual((result["revision"], result["elapsed_ms"]), (3, 250))


class ConversationRouteTests(unittest.TestCase):
    def test_sidebar_lists_sessions_and_preserves_filters(self):
        from core.api import conversations_api

        rows = [{"id": str(uuid4()), "title": "Sessione campione"}]
        with patch.object(conversations_api, "list_conversations", return_value=rows) as load:
            self.assertEqual(conversations_api.conversations(limit=10, include_archived=True), rows)
        load.assert_called_once_with(limit=10, include_archived=True)

    def test_reopening_loads_messages_only_for_the_selected_session(self):
        from core.api import conversations_api

        thread = str(uuid4())
        rows = [{"role": "user", "content": "messaggio campione"}]
        with patch.object(conversations_api, "get_messages", return_value=rows) as load:
            self.assertEqual(conversations_api.conversation_messages(thread, limit=20), rows)
        load.assert_called_once_with(thread, limit=20)


class DiarizationContractTests(unittest.TestCase):
    def test_segments_use_the_largest_positive_speaker_overlap(self):
        from audio_agent.audio_tools import _speaker_for_segment

        tracks = [
            {"start": 0.0, "end": 2.0, "speaker": "A"},
            {"start": 2.0, "end": 5.0, "speaker": "B"},
        ]
        self.assertEqual(_speaker_for_segment(1.75, 4.0, tracks), "B")
        self.assertEqual(_speaker_for_segment(0.1, 1.5, tracks), "A")
        self.assertIsNone(_speaker_for_segment(5.0, 6.0, tracks))


class ServiceStatusContractTests(unittest.TestCase):
    def test_magazzino_reports_service_error_for_the_configured_endpoint(self):
        from core import monitoring

        endpoint = "http://127.0.0.1:8000/probe"
        with (
            patch.dict("os.environ", {"CORA_SERVICE_MAGAZZINO_TELE_URL": endpoint}, clear=True),
            patch.object(monitoring, "ollama_urlopen", side_effect=OSError),
            patch.object(monitoring.shutil, "which", return_value=None),
            patch.object(monitoring, "urlopen") as probe,
        ):
            probe.return_value.__enter__.return_value = SimpleNamespace(status=503)
            rows = {row["id"]: row for row in monitoring.service_status()["services"]}
        probe.assert_called_once_with(endpoint, timeout=1)
        self.assertEqual(rows["magazzino_tele"]["status"], "error")


class EmbeddingContractTests(unittest.TestCase):
    def test_idle_slot_indexes_one_message_with_model_and_dimensions(self):
        from core.domain import background_embeddings as worker

        conn = MagicMock()
        message = {"id": uuid4(), "content": "messaggio campione"}
        context_job = MagicMock()
        context_job.fetchone.return_value = None
        memories = MagicMock()
        memories.fetchall.return_value = []
        messages = MagicMock()
        messages.fetchall.return_value = [message]
        conn.execute.side_effect = [context_job, memories, messages, MagicMock()]
        connection = MagicMock()
        connection.__enter__.return_value = conn
        slot = threading.Lock()
        runtime = SimpleNamespace(
            lock=threading.Lock(), slot=slot, closed=False, last_foreground=float("-inf"), snapshot=lambda: [],
        )
        with (
            patch.object(worker, "runtime", runtime),
            patch.object(worker, "_stop", threading.Event()),
            patch.object(worker, "EMBEDDING_MODEL", "modello-campione"),
            patch.object(worker, "db_connection", return_value=connection),
            patch.object(worker, "embed_batch", return_value=[[0.25, 0.75]]) as embed,
            patch("core.infra.logging.log_event"),
        ):
            self.assertTrue(worker.index_pending_once())
        embed.assert_called_once_with([message["content"]])
        query, parameters = conn.execute.call_args.args
        vector, model, dimensions, identifier = parameters
        self.assertIn("UPDATE messages", query)
        self.assertEqual(vector.to_list(), [0.25, 0.75])
        self.assertEqual((model, dimensions, identifier), ("modello-campione", 2, message["id"]))
        self.assertFalse(slot.locked())


class FrontendContractTests(unittest.TestCase):
    def test_web_build_and_pwa_assets_are_versioned(self):
        frontend = Path(__file__).resolve().parents[1] / "frontend"
        package = json.loads((frontend / "package.json").read_text(encoding="utf-8"))
        self.assertIn("react", package["dependencies"])
        self.assertIn("vite", package["devDependencies"])
        self.assertIn("vite build", package["scripts"]["build"])
        index = (frontend / "index.html").read_text(encoding="utf-8")
        self.assertIn('rel="manifest"', index)
        manifest_path = frontend / "public" / index.split('rel="manifest" href="', 1)[1].split('"', 1)[0].lstrip("/")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertTrue(manifest["start_url"])
        self.assertTrue(manifest["icons"])

    def test_home_work_order_and_goal_groups_use_the_versioned_source(self):
        root = Path(__file__).resolve().parents[1]
        source = json.loads((root / "docs/project-status.json").read_text(encoding="utf-8"))
        generated = root / "frontend/src/project-status.generated.json"
        self.assertEqual(source, json.loads(generated.read_text(encoding="utf-8")))
        categories = {entry["id"] for entry in source["categories"]}
        self.assertEqual(categories, {"M1", "M2", "M3", "M4"})
        self.assertEqual({entry["category"] for entry in source["goals"]}, categories)
        work = sorted(source["nextWork"], key=lambda entry: entry["order"])
        self.assertEqual({entry["id"] for entry in work}, {"W1", "W2", "W3"})
        self.assertEqual(len({entry["order"] for entry in work}), len(work))
        self.assertTrue(all(entry["category"] in categories for entry in work))

    def test_home_and_atlas_projection_share_the_versioned_catalog(self):
        frontend = Path(__file__).resolve().parents[1] / "frontend"
        atlas = json.loads((frontend / "src/tree/cora-plan.snapshot.json").read_text(encoding="utf-8"))
        home = (frontend / "src/components/Home.tsx").read_text(encoding="utf-8")
        app = (frontend / "src/App.tsx").read_text(encoding="utf-8")
        self.assertIn('href: "#homepage-schema-albero"', home)
        self.assertIn("homepage-schema-albero", app)
        self.assertTrue(atlas["revision"])
        stars = {node["id"] for node in atlas["nodes"] if node.get("classification") == "star"}
        groups = atlas["v3"]["atAGlanceReview"]["regionGroups"]
        projected = [node_id for region in groups for group in region["groups"] for node_id in group["starIds"]]
        self.assertEqual(len(projected), len(stars))
        self.assertEqual(set(projected), stars)
