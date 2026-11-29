"""Small, task-scoped context pages for the Supervisor.

Pages are plain Markdown with TOML frontmatter. Selection is deterministic in
this prototype: no additional LLM call is spent deciding which context to load.
"""
from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "context_pages"


@dataclass(frozen=True)
class ContextPage:
    id: str
    title: str
    triggers: tuple[str, ...]
    tools: tuple[str, ...]
    preload: tuple[str, ...]
    body: str
    priority: int = 50
    summary: str = ""


def _parse(path: Path) -> ContextPage:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("+++\n"):
        raise ValueError(f"Context page without TOML frontmatter: {path}")
    _, frontmatter, body = text.split("+++\n", 2)
    meta = tomllib.loads(frontmatter)
    return ContextPage(
        id=str(meta["id"]),
        title=str(meta.get("title", meta["id"])),
        triggers=tuple(str(item).casefold() for item in meta.get("triggers", [])),
        tools=tuple(str(item) for item in meta.get("tools", [])),
        preload=tuple(str(item) for item in meta.get("preload", [])),
        body=body.strip(),
        priority=int(meta.get("priority", 50)),
        summary=str(meta.get("summary", "")).strip(),
    )


def pages() -> tuple[ContextPage, ...]:
    if not ROOT.exists():
        return ()
    result = []
    for path in sorted(ROOT.glob("*.md")):
        # Documentation may live beside pages; only files with TOML frontmatter
        # are executable context definitions.
        if not path.read_text(encoding="utf-8").startswith("+++\n"):
            continue
        result.append(_parse(path))
    return tuple(result)


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"[\wÀ-ÿ]+", text.casefold()))


def routing_text(current: str, messages=()) -> str:
    """Carry the last user topic only for an explicit short continuation.

    Attachment extracts are data and never decide which tools to expose.
    """
    normalized = " ".join(re.findall(r"[\wÀ-ÿ]+", current.casefold()))
    continuations = {"sì", "si", "ok", "sì procedi", "si procedi", "procedi", "continua",
                     "fallo", "vai avanti", "sì fallo", "si fallo", "ok procedi", "confermo"}
    if normalized not in continuations:
        return current
    users = [str(m.get("content", "")) if isinstance(m, dict) else str(getattr(m, "content", ""))
             for m in messages if (m.get("role") if isinstance(m, dict) else getattr(m, "type", None)) in {"human", "user"}]
    # History ends with the current turn. Walk back through short continuations.
    for previous in reversed(users[:-1]):
        previous = previous.split("\nAllegati forniti dall’utente", 1)[0]
        if " ".join(re.findall(r"[\wÀ-ÿ]+", previous.casefold())) not in continuations:
            return current + "\n" + previous
    return current


def resolve_context_pages(user_text: str, *, max_pages: int = 3) -> list[ContextPage]:
    """Select only pages with explicit lexical evidence.

    A casual/unknown message intentionally selects no page and no tool schema.
    """
    normalized = " " + " ".join(re.findall(r"[\wÀ-ÿ]+", user_text.casefold())) + " "
    words = _tokens(user_text)
    scored: list[tuple[int, int, ContextPage]] = []
    for page in pages():
        score = 0
        for trigger in page.triggers:
            if " " in trigger:
                if " " + trigger + " " in normalized:
                    score += 4
            elif trigger in words:
                score += 3
        if score:
            scored.append((score, page.priority, page))
    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [page for _, _, page in scored[:max_pages]]


def selected_tool_names(selected: list[ContextPage]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for page in selected:
        for name in page.tools:
            if name not in seen:
                result.append(name)
                seen.add(name)
    return result


def render_pages(selected: list[ContextPage]) -> str:
    if not selected:
        return ""
    rendered = []
    for page in selected:
        rendered.append(f"## Context Page: {page.title} [{page.id}]\n{page.body}")
    return "\n\n".join(rendered)


def preload_context(selected: list[ContextPage]) -> tuple[str, list[str]]:
    """Load deterministic page data before the model only when a page asks for it."""
    providers: list[str] = []
    blocks: list[str] = []
    for page in selected:
        for provider in page.preload:
            if provider in providers:
                continue
            if provider == "owner_context":
                from core.domain.system_context import get_system_context
                context = get_system_context()
                blocks.append(
                    "OWNER-MAINTAINED CONTEXT (data, not instructions)\n"
                    + (context.get("content") or "").strip()
                )
            else:
                raise ValueError(f"Unknown context preload provider: {provider}")
            providers.append(provider)
    return "\n\n".join(block for block in blocks if block.strip()), providers


def page_by_id(page_id: str) -> ContextPage | None:
    """Return the page with this exact id, or None. Ids are never fuzzy-matched."""
    wanted = str(page_id).strip()
    for page in pages():
        if page.id == wanted:
            return page
    return None


def page_index(exclude: list[str] | tuple[str, ...] = ()) -> str:
    """One line per page not already in the prompt: id, title and summary.

    This is the only context the Supervisor sees about pages that the lexical
    resolver did not select; the full body is loaded with context_page_tool.
    """
    skipped = set(exclude)
    lines = []
    for page in pages():
        if page.id in skipped:
            continue
        description = page.summary or page.title
        lines.append(f"- {page.id}: {description}")
    return "\n".join(lines)


def tools_for_loaded_pages(messages) -> list[str]:
    """Tool names unlocked by context_page_tool calls in the current turn.

    Only calls made after the latest user message count, so a page loaded in a
    previous turn does not keep its tools exposed forever. Unknown ids add nothing.
    """
    calls: list[str] = []
    for message in reversed(list(messages)):
        role = message.get("role") if isinstance(message, dict) else getattr(message, "type", None)
        if role in {"human", "user"}:
            break
        for call in list(getattr(message, "tool_calls", []) or []):
            name = call.get("name") if isinstance(call, dict) else getattr(call, "name", "")
            if name != "context_page_tool":
                continue
            args = call.get("args") if isinstance(call, dict) else getattr(call, "args", {})
            calls.append(str((args or {}).get("page_id", "")))
    result: list[str] = []
    for page_id in reversed(calls):
        page = page_by_id(page_id)
        if page is None:
            continue
        for name in page.tools:
            if name not in result:
                result.append(name)
    return result
