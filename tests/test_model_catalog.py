"""Model catalog parsing, community signals, downloads and the worker pull endpoint."""
import io
import json
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from core import model_catalog as catalog
from core import model_downloads as downloads

LIBRARY = '''
<li class="flex items-baseline border-b"><a href="/library/qwen3" class="group w-full space-y-5">
  <div title="qwen3"><h2><span>qwen3</span></h2>
  <p class="max-w-lg break-words text-neutral-800 text-md">Qwen3 &amp; friends, dense and MoE.</p></div>
  <div><span  class="inline-flex items-center rounded-md bg-indigo-50">tools</span>
  <span  class="inline-flex items-center rounded-md bg-indigo-50">thinking</span>
  <span  class="inline-flex items-center rounded-md bg-[#ddf4ff]">0.6b</span>
  <span  class="inline-flex items-center rounded-md bg-[#ddf4ff]">8b</span></div>
  <p class="flex space-x-5 text-[13px] font-medium text-neutral-500"><span>45.7M</span><span>&nbsp;Pulls</span>
  <span>58</span><span>&nbsp;Tags</span><span>Updated&nbsp;</span><span>1 year ago</span></p></a></li>
<li><a href="/library/gemma3" class="group w-full space-y-5"><p class="max-w-lg x">Gemma.</p>
  <span  class="inline-flex items-center">vision</span>
  <p class="text-neutral-500"><span>12K</span><span>Pulls</span></p></a></li>'''
TAGS = '''<a href="/library/qwen3:latest">latest</a><p>5.2GB · 40K context</p>
<a href="/library/qwen3:latest">again</a><a href="/library/qwen3:0.6b">0.6b</a><span>523MB</span>'''


class ParsingTests(unittest.TestCase):
    def test_ollama_library_cards_and_tags(self):
        rows = catalog.parse_ollama_library(LIBRARY)
        self.assertEqual([r["name"] for r in rows], ["qwen3", "gemma3"])
        qwen = rows[0]
        self.assertEqual((qwen["rank"], qwen["pulls"], qwen["updated"]), (1, 45_700_000, "1 year ago"))
        self.assertEqual(qwen["capabilities"], ["tools", "thinking"])
        self.assertEqual(qwen["sizes"], ["0.6b", "8b"])
        self.assertEqual(qwen["description"], "Qwen3 & friends, dense and MoE.")
        self.assertEqual(rows[1]["pulls"], 12_000)
        self.assertEqual(catalog.parse_ollama_tags(TAGS, "qwen3"),
                         [{"model": "qwen3:latest", "size_bytes": 5_200_000_000}, {"model": "qwen3:0.6b", "size_bytes": 523_000_000}])

    def test_hugging_face_row_reads_tools_licence_language_and_base(self):
        row = catalog._hf_row({"id": "unsloth/Qwen3-8B-GGUF", "likes": 165, "downloads": 213866, "trendingScore": 3,
                               "lastModified": "2026-06-08T00:00:00Z",
                               "tags": ["gguf", "license:apache-2.0", "en", "it", "base_model:Qwen/Qwen3-8B", "base_model:quantized:Qwen/Qwen3-8B"],
                               "gguf": {"total": 8_190_735_360, "context_length": 40960, "chat_template": "{% if tools %}..."}})
        self.assertEqual((row["licence"], row["italian"], row["tools"], row["base_model"], row["context"]),
                         ("apache-2.0", True, True, "Qwen/Qwen3-8B", 40960))
        self.assertFalse(catalog._hf_row({"id": "a/b", "tags": [], "gguf": {}})["tools"])

    def test_only_problem_like_discussions_count_and_pull_requests_are_ignored(self):
        reports = catalog.problem_reports([
            {"title": "Tool calling broken with Ollama", "isPullRequest": False, "status": "open", "createdAt": "2026-11-01", "url": "u1"},
            {"title": "Upload app.py", "isPullRequest": True, "status": "open", "url": "u2"},
            {"title": "Listed on OpenModelMap", "isPullRequest": False, "status": "open", "url": "u3"},
            {"title": "Il modello non funziona in italiano", "isPullRequest": False, "status": "closed", "url": "u4"},
        ])
        self.assertEqual([r["url"] for r in reports], ["u1", "u4"])

    def test_unfiltered_fine_tunes_are_hidden_unless_asked(self):
        rows = [{"id": "hf:a/Qwen-abliterated-GGUF", "name": "a/Qwen-abliterated-GGUF", "source": "huggingface"},
                {"id": "hf:o/Qwen3.8-27B-OBLITERATED", "name": "o/Qwen3.8-27B-OBLITERATED", "source": "huggingface"},
                {"id": "hf:b/Qwen-GGUF", "name": "b/Qwen-GGUF", "source": "huggingface"}]
        with patch.object(catalog, "hf_models", return_value=[dict(r) for r in rows]), patch.object(catalog, "openrouter_ids", return_value={"b/qwen-gguf"}):
            shown = catalog.catalog("apprezzati")
            everything = catalog.catalog("apprezzati", include_unfiltered=True)
        self.assertEqual([i["name"] for i in shown["items"]], ["b/Qwen-GGUF"])
        self.assertEqual(shown["hidden_unfiltered"], 2)
        self.assertTrue(shown["items"][0]["on_openrouter"])
        self.assertEqual(len(everything["items"]), 3)
        with self.assertRaises(ValueError):
            catalog.catalog("sconosciuta")


class DownloadTests(unittest.TestCase):
    def wait(self, job_id):
        for _ in range(100):
            job = next(j for j in downloads.jobs() if j["id"] == job_id)
            if job["status"] != "running":
                return job
            time.sleep(0.02)
        self.fail("download did not finish")

    def test_names_are_validated_and_a_switched_off_worker_refuses(self):
        for bad in ("http://evil/x", "qwen3;rm", "hf.co/only-owner", "../x"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                downloads.start("local", bad)
        with patch("core.api.machines_api._find", return_value={"id": "w", "enabled": False}):
            with self.assertRaises(ValueError):
                downloads.start("w", "qwen3:8b")

    def test_local_pull_reports_progress_and_completion_or_the_error(self):
        lines = [b'{"status":"pulling manifest"}\n', b'{"status":"downloading","total":100,"completed":50}\n', b'{"status":"success"}\n']
        with patch("core.infra.ollama_transport.urlopen", return_value=io.BytesIO(b"".join(lines))):
            job = self.wait(downloads.start("local", "hf.co/unsloth/Qwen3-8B-GGUF:Q4_K_M")["id"])
        self.assertEqual((job["status"], job["total_bytes"], job["completed_bytes"]), ("completed", 100, 50))
        with patch("core.infra.ollama_transport.urlopen", return_value=io.BytesIO(b'{"error":"pull model manifest: file does not exist"}\n')):
            job = self.wait(downloads.start("local", "qwen3:999b")["id"])
        self.assertEqual(job["status"], "failed")
        self.assertIn("does not exist", job["error"])


class WorkerPullTests(unittest.TestCase):
    def test_pull_requires_auth_validates_name_and_runs_one_at_a_time(self):
        from worker import worker
        started = threading.Event()
        def slow_pull(model):
            started.set()
        with patch.object(worker, "TOKEN", "s" * 40), patch.object(worker, "_pull", side_effect=slow_pull):
            worker._pull_state.update(status="idle", model=None)
            server = ThreadingHTTPServer(("127.0.0.1", 0), worker.Handler)
            thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
            def call(path, body=None, token="s" * 40):
                data = None if body is None else json.dumps(body).encode()
                request = Request(f"http://127.0.0.1:{server.server_port}{path}", data=data,
                                  headers={"X-Cora-Worker-Token": token, "Content-Type": "application/json"})
                return build_opener(ProxyHandler({})).open(request, timeout=2)
            try:
                for body, token, code in [({"model": "qwen3:8b"}, "wrong", 403), ({"model": "x;y"}, "s" * 40, 422)]:
                    with self.assertRaises(HTTPError) as error:
                        call("/pull", body, token)
                    self.assertEqual(error.exception.code, code)
                with call("/pull", {"model": "hf.co/unsloth/Qwen3-8B-GGUF:Q4_K_M"}) as response:
                    self.assertEqual(response.status, 202)
                self.assertTrue(started.wait(2))
                with call("/pull-status") as response:
                    self.assertEqual(json.load(response)["model"], "hf.co/unsloth/Qwen3-8B-GGUF:Q4_K_M")
                with self.assertRaises(HTTPError) as error:  # still "running": the fake pull never finishes
                    call("/pull", {"model": "qwen3:8b"})
                self.assertEqual(error.exception.code, 409)
            finally:
                worker._pull_state.update(status="idle", model=None)
                server.shutdown(); server.server_close(); thread.join()


if __name__ == "__main__":
    unittest.main()
