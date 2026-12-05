"""Whisper library: owner-chosen transcription model, checked before activation."""
import hashlib
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from core import whisper_models


def _prepare(path: Path, model: str) -> Path:
    path.mkdir(parents=True)
    files = {}
    for name in ("model.bin", "config.json", "tokenizer.json"):
        (path / name).write_bytes(name.encode() + model.encode())
        files[name] = hashlib.sha256((path / name).read_bytes()).hexdigest()
    (path / "cora-model.json").write_text(json.dumps(
        {"version": 1, "model": model, "revision": "a" * 40, "sha256": files}))
    return path


class WhisperLibraryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.legacy = _prepare(self.root / "whisper", "small")
        self.env = patch.dict(os.environ, {"CORA_WHISPER_MODEL": str(self.legacy)})
        self.env.start()
        os.environ.pop("CORA_WHISPER_LIBRARY", None)

    def tearDown(self):
        self.env.stop()

    def test_docker_model_stays_active_until_the_owner_chooses(self):
        self.assertEqual(whisper_models.library(), self.root / "whisper-library")
        self.assertEqual(whisper_models.configured_path(), str(self.legacy))
        self.assertEqual([r["model"] for r in whisper_models.installed()], ["small"])
        rows = {r["model"]: r for r in whisper_models.status()["models"]}
        self.assertTrue(rows["small"]["active"] and rows["small"]["measured"])
        self.assertFalse(rows["medium"]["installed"])

    def test_activation_checks_files_and_switches_the_engine_path(self):
        medium = _prepare(whisper_models.library() / "medium", "medium")
        whisper_models.activate("medium")
        self.assertEqual(whisper_models.configured_path(), str(medium))
        from audio_agent.audio_tools import whisper_model
        self.assertEqual(whisper_model(), str(medium))
        # A damaged file is refused and the active choice does not change.
        (self.legacy / "model.bin").write_bytes(b"altered")
        with self.assertRaises(ValueError):
            whisper_models.activate("small")
        self.assertEqual(whisper_models.configured_path(), str(medium))
        # A model removed from disk falls back to the Docker setting.
        for f in medium.iterdir():
            f.unlink()
        self.assertEqual(whisper_models.configured_path(), str(self.legacy))
        with self.assertRaises(ValueError):
            whisper_models.activate("turbo")

    def test_download_runs_once_and_never_activates(self):
        def fake_prepare(name, destination):
            time.sleep(0.2)
            _prepare(destination, name)
            return {"status": "prepared", "revision": "b" * 40}
        with patch.object(whisper_models, "_run_prepare", side_effect=fake_prepare):
            job = whisper_models.start_download("base")
            self.assertEqual(job["status"], "running")
            with self.assertRaises(RuntimeError):
                whisper_models.start_download("tiny")
            for _ in range(50):
                if whisper_models.status()["download"]["status"] != "running":
                    break
                time.sleep(0.05)
        self.assertEqual(whisper_models.status()["download"]["status"], "completed")
        self.assertIn("base", [r["model"] for r in whisper_models.installed()])
        self.assertEqual(whisper_models.configured_path(), str(self.legacy))
        with self.assertRaises(ValueError):
            whisper_models.start_download("base")
        with self.assertRaises(ValueError):
            whisper_models.start_download("../etc")

    def test_only_the_download_process_may_reach_hugging_face(self):
        from types import SimpleNamespace
        done = SimpleNamespace(returncode=0, stderr="", stdout='log\n{"status": "prepared", "model": "tiny", "revision": "' + "c" * 40 + '"}\n')
        with patch.dict(os.environ, {"HF_HUB_OFFLINE": "1"}), \
             patch("core.whisper_models.subprocess.run", return_value=done) as run:
            manifest = whisper_models._run_prepare("tiny", self.root / "lib" / "tiny")
            self.assertEqual(os.environ["HF_HUB_OFFLINE"], "1")
        self.assertEqual(manifest["revision"], "c" * 40)
        args, kwargs = run.call_args
        self.assertEqual(args[0][1:5], ["-m", "audio_agent.model_setup", "--model", "tiny"])
        self.assertEqual(kwargs["env"]["HF_HUB_OFFLINE"], "0")
        failed = SimpleNamespace(returncode=1, stdout="", stderr="Traceback\nValueError: Unknown public Whisper model\n")
        with patch("core.whisper_models.subprocess.run", return_value=failed):
            with self.assertRaisesRegex(RuntimeError, "Unknown public Whisper model"):
                whisper_models._run_prepare("tiny", self.root / "x")


if __name__ == "__main__":
    unittest.main()
