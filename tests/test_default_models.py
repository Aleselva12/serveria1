import unittest
from unittest.mock import patch

import core.default_models as default_models


class DefaultModelsTests(unittest.TestCase):
    def setUp(self):
        with default_models._lock:
            default_models._state.update(running=False, current_model=None, completed=[], failed=[], last_error=None)

    def test_status_preserves_extra_installed_models(self):
        installed = [
            {"name": "qwen3:30b"},
            {"name": "qwen3:1.7b"},
            {"name": "qwen3:8b"},
            {"name": "bge-m3:latest"},
        ]
        with patch.object(default_models, "list_ollama_models", return_value=installed):
            status = default_models.status()
        self.assertIn("qwen3.5:4b", status["missing"]["base"])
        self.assertNotIn("qwen3:1.7b", [m["name"] for m in status["packs"]["base"]])
        self.assertEqual(len(default_models.DEFAULT_MODELS), 4)
        self.assertIn("gemma4:26b", [m["name"] for m in status["packs"]["now"]])
        self.assertIn("qwen3-coder:30b-a3b-q4_K_M", [m["name"] for m in status["packs"]["future"]])

    def test_start_download_only_pulls_missing_defaults(self):
        installed = [
            {"name": "qwen3:30b"},
            {"name": "qwen3:8b"},
            {"name": "bge-m3:latest"},
        ]
        with patch.object(default_models, "list_ollama_models", return_value=installed),              patch.object(default_models.threading, "Thread") as thread:
            status = default_models.start_download("base")
        self.assertTrue(status["running"])
        self.assertEqual(status["pack"], "base")
        args = thread.call_args.kwargs["args"]
        self.assertEqual(args, ("base", ["qwen3.5:4b"]))
        thread.return_value.start.assert_called_once()


if __name__ == "__main__":
    unittest.main()
