import unittest
from unittest.mock import patch

from pydantic import ValidationError

from core.domain import automation_language as language
from core.domain.automation_language import Intent, clarify, propose


def entry(name, *fields, effect="read", policy="auto"):
    return {"id": language.READS[name], "kind": "tool", "capabilities": [
        {"id": name, "tool_id": name, "effect": effect, "actor": "test", "permissions": [{"policy": policy}],
         "input_schema": {"properties": {key: {} for key in fields}}}]}


class LanguageTests(unittest.TestCase):
    def test_offline_weekdays(self):
        with patch("core.domain.automation_reminders.schedule") as send:
            result = propose("Dal lunedì al venerdì alle 18 ricordami «È ora di divertirti su Cora!»", "personal", [])
            send.assert_not_called()
        start, end = result["draft"]["nodes"]
        self.assertEqual(start["config"]["schedule"], {"time": "18:00", "days": list(range(5)),
                                                       "enabled": False, "mode": "dry_run"})
        self.assertEqual(end["config"], {"destination": "inbox"})
        self.assertEqual(end["label"], "È ora di divertirti su Cora!")

    def test_customer_branches_use_only_fixtures(self):
        intent = Intent(avvio="mail.received", account="a", filtro_mail="preventivo", cliente=True,
                        risultato="push", testo="Controlla la richiesta")
        tools = [entry("mail", "message_id", "account", "phrase"), entry("cliente", "query", "exact_sender")]
        with patch.object(language, "interpret", return_value=(intent, "test")), \
             patch("core.domain.automation_reminders.schedule") as send:
            result = propose("Avvisami", "business", tools)
            send.assert_not_called()
        self.assertEqual(result["paths"], [["start", "mail", "filter", "cliente", "result"],
                                            ["start", "mail", "filter", "skip"]])
        self.assertEqual(result["draft"]["nodes"][0]["config"]["area"], "business")
        self.assertEqual(result["draft"]["nodes"][3]["config"]["query"], "{{mail.sender}}")

    def test_missing_unsupported_and_injected_inputs(self):
        for plan in [Intent(), Intent(avvio="mail.received", risultato="run"),
                     Intent(avvio="orario", ora="10:00", risultato="run"),
                     Intent(avvio="manuale", risultato="push", testo="{{input.privato}}"),
                     Intent(avvio="manuale", risultato="inbox", testo="ok", cliente=True)]:
            self.assertTrue(clarify(plan))
        for extra in ({"enabled": True}, {"tool_id": "untrusted"}, {"giorni": [True]}):
            with self.assertRaises(ValidationError):
                Intent(**extra)

    def test_no_fallback_to_broader_capability(self):
        plan = Intent(avvio="manuale", cerca="server", risultato="run")
        with patch.object(language, "interpret", return_value=(plan, "test")):
            for catalog in ([], [entry("server", effect="write")], [entry("server", policy="blocked")]):
                self.assertIn("question", propose("Stato", "personal", catalog))

    def test_memory_is_a_proposal_in_the_selected_scope(self):
        plan = Intent(avvio="library.added", risultato="memory", testo="Verificare il listino")
        with patch.object(language, "interpret", return_value=(plan, "test")):
            result = propose("Listino", "business", [])
        self.assertEqual(result["draft"]["nodes"][-1]["config"]["memoryScope"], "aziendale")
        self.assertNotIn("id", result["draft"])
