"""Progressive context for the Supervisor: page index + context_page_tool."""
import importlib.util
import os
import unittest
from unittest.mock import patch

from core.context_pages import page_by_id, page_index, pages, tools_for_loaded_pages

HAS_GRAPH_DEPS = all(importlib.util.find_spec(name) for name in ("langgraph", "langchain_core", "psycopg"))


def call(page_id, ident="1"):
    return {"name": "context_page_tool", "args": {"page_id": page_id}, "id": ident, "type": "tool_call"}


class _Msg:
    def __init__(self, type_, tool_calls=None):
        self.type = type_
        self.tool_calls = tool_calls or []


class ContextPageIndexTests(unittest.TestCase):
    def test_every_page_has_a_one_line_summary(self):
        for page in pages():
            self.assertTrue(page.summary, page.id)
            self.assertNotIn("\n", page.summary)

    def test_index_lists_only_unselected_pages(self):
        index = page_index(["system", "calendar"])
        ids = [line[2:].split(":", 1)[0] for line in index.splitlines()]
        self.assertNotIn("system", ids)
        self.assertNotIn("calendar", ids)
        self.assertEqual(set(ids), {page.id for page in pages()} - {"system", "calendar"})
        self.assertEqual(page_index([page.id for page in pages()]), "")

    def test_index_stays_small(self):
        # The index replaces full pages: it must cost far less than loading them.
        full = sum(len(page.body) for page in pages())
        self.assertLess(len(page_index()), full / 2)

    def test_lookup_is_exact(self):
        self.assertEqual(page_by_id("calendar").id, "calendar")
        self.assertIsNone(page_by_id("Calendar"))
        self.assertIsNone(page_by_id("cal"))

    def test_loaded_page_unlocks_its_tools_only_in_the_current_turn(self):
        current = [_Msg("human"), _Msg("ai", [call("calendar")])]
        self.assertEqual(tools_for_loaded_pages(current), list(page_by_id("calendar").tools))
        previous_turn = [_Msg("ai", [call("calendar")]), _Msg("human")]
        self.assertEqual(tools_for_loaded_pages(previous_turn), [])

    def test_unknown_page_unlocks_nothing(self):
        self.assertEqual(tools_for_loaded_pages([_Msg("human"), _Msg("ai", [call("root")])]), [])

    def test_owner_page_unlocks_no_tools(self):
        msgs = [_Msg("human"), _Msg("ai", [call("owner_context")])]
        self.assertEqual(tools_for_loaded_pages(msgs), [])


@unittest.skipUnless(HAS_GRAPH_DEPS, "Requires langgraph, langchain_core and psycopg")
class SupervisorContextIndexGraphTests(unittest.TestCase):
    def _prompt(self, text, manual=None):
        import graph
        with patch("graph.preload_context", return_value=("", [])), \
                patch("graph.with_permanent_context", side_effect=lambda s, **_: s):
            return graph._runtime_system_prompt([], text, manual)

    def test_disabled_by_default(self):
        with patch.dict(os.environ, {"CORA_SUPERVISOR_CONTEXT_INDEX": ""}):
            prompt, _, _, names = self._prompt("ciao")
        self.assertNotIn("context_page_tool", names)
        self.assertNotIn("INDICE CONTESTI", prompt)

    def test_enabled_adds_index_and_tool_without_full_pages(self):
        with patch.dict(os.environ, {"CORA_SUPERVISOR_CONTEXT_INDEX": "true"}):
            prompt, _, selected, names = self._prompt("ciao")
        self.assertEqual(selected, [])
        self.assertEqual(names, ["context_page_tool"])
        self.assertIn("INDICE CONTESTI", prompt)
        self.assertIn("- calendar:", prompt)
        self.assertNotIn("Context Page: Calendario", prompt)

    def test_selected_pages_are_not_repeated_in_index(self):
        with patch.dict(os.environ, {"CORA_SUPERVISOR_CONTEXT_INDEX": "true"}):
            prompt, _, selected, names = self._prompt("che impegni ho in calendario?")
        self.assertIn("calendar", selected)
        self.assertNotIn("- calendar:", prompt)
        self.assertIn("context_page_tool", names)

    def test_manual_selection_wins(self):
        with patch.dict(os.environ, {"CORA_SUPERVISOR_CONTEXT_INDEX": "true"}):
            prompt, _, _, names = self._prompt("ciao", ["calculator_tool"])
        self.assertEqual(names, ["calculator_tool"])
        self.assertNotIn("INDICE CONTESTI", prompt)

    def test_tool_is_a_parallel_safe_read_that_returns_to_the_model(self):
        from langchain_core.messages import AIMessage, ToolMessage

        import graph
        self.assertIn("context_page_tool", graph.PARALLEL_READ_TOOLS)
        self.assertNotIn("context_page_tool", graph.TERMINAL_DELEGATION_TOOLS)
        ai = AIMessage(content="", tool_calls=[call("calendar")])
        state = {"messages": [ai, ToolMessage(content="{}", tool_call_id="1")]}
        self.assertEqual(graph.after_tools(state), "agent")

    def test_permission_is_declared(self):
        from core.permissions import validate_permission_configuration
        self.assertTrue(validate_permission_configuration()["valid"])

    def test_shadow_router_ignores_context_loading(self):
        from langchain_core.messages import AIMessage

        from core.shadow_router import primary_route
        msgs = [AIMessage(content="", tool_calls=[call("calendar")]),
                AIMessage(content="", tool_calls=[{"name": "calendar_list_events", "args": {}, "id": "2"}])]
        self.assertEqual(primary_route(msgs), "calendar")


if __name__ == "__main__":
    unittest.main()
