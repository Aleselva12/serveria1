"""Prova Cora: verdicts, the full trial with a fake provider, and the hub warnings."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import model_trials as mt


def reply(content="", tool_calls=None, eval_count=50, eval_ns=10_000_000_000):
    return {"message": {"role": "assistant", "content": content, **({"tool_calls": tool_calls} if tool_calls else {})},
            "eval_count": eval_count, "eval_duration": eval_ns, "prompt_eval_count": 40, "prompt_eval_duration": 4_000_000_000,
            "load_duration": 2_000_000_000, "total_duration": 16_000_000_000}


class FakeModel:
    """Answers the four fixed probes like a good (or bad) model would."""
    def __init__(self, tools="pass", italian=True):
        self.tools, self.italian, self.payloads = tools, italian, []

    def __call__(self, machine_id, payload):
        self.payloads.append(payload)
        text = payload["messages"][0]["content"]
        if "tools" in payload:
            if self.tools == "unsupported":
                raise mt.Unsupported()
            if self.tools == "no_call":
                return reply("Ecco i documenti.")
            folder = "clienti" if self.tools == "pass" else "fatture"
            return reply(tool_calls=[{"function": {"name": "library_list", "arguments": {"folder": folder}}}])
        if "CONFERMATO" in text:
            return reply("CONFERMATO")
        if "JSON" in text:
            return reply('```json\n{"citta": "Brescia", "provincia": "BS"}\n```')
        return reply("Un preventivo serve al cliente per conoscere il prezzo e le condizioni del lavoro che si propone di fare."
                     if self.italian else "A quote tells the customer the price and the terms of the job.")


class VerdictTests(unittest.TestCase):
    def test_italian_exact_word_json_and_tools(self):
        self.assertTrue(mt.italian("Il preventivo è un documento che indica il prezzo per il cliente."))
        self.assertFalse(mt.italian("The quote is a document that tells the price to the customer."))
        self.assertFalse(mt.italian(""))
        self.assertTrue(mt.exact_word("<think>ok</think>\nCONFERMATO.", "CONFERMATO"))
        self.assertFalse(mt.exact_word("Certo! CONFERMATO", "CONFERMATO"))
        self.assertTrue(mt.valid_json('{"citta": "Brescia", "provincia": "BS"}'))
        self.assertFalse(mt.valid_json('{"city": "Brescia"}'))
        self.assertEqual(mt.tool_verdict({"tool_calls": [{"function": {"name": "library_list", "arguments": '{"folder": "Clienti"}'}}]}), "pass")
        self.assertEqual(mt.tool_verdict({"tool_calls": [{"function": {"name": "other", "arguments": {}}}]}), "fail")
        self.assertEqual(mt.tool_verdict({"content": "no"}), "no_call")


class TrialTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.file = Path(temp.name) / "trials.json"
        patcher = patch.dict(os.environ, {"CORA_MODEL_TRIALS_FILE": str(self.file)})
        patcher.start(); self.addCleanup(patcher.stop)

    def test_good_model_passes_everything_and_no_output_text_is_stored(self):
        fake = FakeModel()
        trial = mt.run_trial("local", "qwen3:8b", "Server", chat=fake,
                             declared=lambda m, n: {"capabilities": ["completion", "tools", "thinking"], "context_max": 40960})
        self.assertEqual(trial["status"], "completed")
        self.assertEqual({k: v["status"] for k, v in trial["results"].items()},
                         {"italiano": "pass", "istruzioni": "pass", "json": "pass", "strumenti": "pass"})
        self.assertEqual(trial["metrics"]["generation_tps"], 5.0)
        self.assertTrue(all(p.get("think") is False for p in fake.payloads))  # thinking models: off for speed and comparability
        stored = self.file.read_text()
        self.assertNotIn("preventivo serve", stored)
        self.assertNotIn("Brescia", stored)
        self.assertEqual(mt.latest("local", "qwen3:8b")["id"], trial["id"])

    def test_model_without_tools_is_marked_unsupported_without_sending_tools(self):
        fake = FakeModel()
        trial = mt.run_trial("local", "gemma3:4b", "Server", chat=fake,
                             declared=lambda m, n: {"capabilities": ["completion", "vision"], "context_max": 131072})
        self.assertEqual(trial["results"]["strumenti"]["status"], "unsupported")
        self.assertFalse(any("tools" in p for p in fake.payloads))
        self.assertFalse(any("think" in p for p in fake.payloads))

    def test_wrong_or_missing_calls_and_provider_refusal(self):
        for behaviour, expected in (("fail", "fail"), ("no_call", "fail"), ("unsupported", "unsupported")):
            with self.subTest(behaviour=behaviour):
                trial = mt.run_trial("local", "m", "Server", chat=FakeModel(tools=behaviour), declared=lambda m, n: {})
                self.assertEqual(trial["results"]["strumenti"]["status"], expected)

    def test_english_reply_fails_italian_and_a_dead_provider_ends_as_failed(self):
        trial = mt.run_trial("local", "m", "Server", chat=FakeModel(italian=False), declared=lambda m, n: {})
        self.assertEqual(trial["results"]["italiano"]["status"], "fail")

        def down(machine_id, payload):
            raise ConnectionRefusedError()
        trial = mt.run_trial("local", "m", "Server", chat=down, declared=lambda m, n: {})
        self.assertEqual(trial["status"], "failed")
        self.assertEqual(json.loads(self.file.read_text())[-1]["status"], "failed")


    def test_required_reasoning(self):
        fake=FakeModel()
        result=mt.run_trial("local","q","test",chat=fake,declared=lambda *_:dict(capabilities=["tools","thinking"],thinking_values=[True]))
        self.assertEqual(result["status"],"completed")
        self.assertTrue(all(x["think"] is True and x["options"]["num_predict"]>=1536 for x in fake.payloads))

    def test_length_is_inconclusive(self):
        limits=[]
        def short(_,p):
            limits.append(p["options"]["num_predict"])
            return dict(done_reason="length")
        result=mt.run_trial("local","q","test",chat=short,declared=lambda *_:{})
        self.assertEqual(result["status"],"failed")
        self.assertIn("inconclusiva",result["error"])
        self.assertEqual(limits,[160,512])
        self.assertFalse(result["results"])

class HubWarningTests(unittest.TestCase):
    def test_warnings(self):
        from core.api.models_hub_api import _warnings
        no_tools = {"declared": {"capabilities": ["completion", "vision"]}, "last_trial": None}
        self.assertIn("non supporta gli strumenti", _warnings(no_tools, True)[0])
        self.assertIn("Mai provato", _warnings(no_tools, True)[-1])
        failed = {"declared": {"capabilities": ["tools"]}, "last_trial": {"results": {"strumenti": {"status": "fail"}}}}
        self.assertEqual(_warnings(failed, True), ["Ha fallito la Prova Cora sugli strumenti."])
        good = {"declared": {"capabilities": ["tools"]}, "last_trial": {"results": {"strumenti": {"status": "pass"}}}}
        self.assertEqual(_warnings(good, True), [])
        self.assertIn("non trovato", _warnings(None, True)[0])


if __name__ == "__main__":
    unittest.main()
