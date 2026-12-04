"""Model catalog: what exists, what the community thinks, what fits.

Public sources only, read from the server with a generic client name and no user
data: the Ollama library (popularity, capabilities, sizes), the Hugging Face Hub
(likes, downloads, trend, licence, languages, GGUF files, discussions) and the
OpenRouter catalogue (is the model also served publicly). Results are cached for
a few hours. Nothing here downloads or changes a model.
"""
from __future__ import annotations

import html
import json
import re
import threading
import time
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

TTL = 6 * 3600
USER_AGENT = "Cora-model-catalog/1"
_cache: dict = {}
_lock = threading.RLock()

# Fine-tunes that remove safety filters: hidden unless the owner asks for them.
UNFILTERED = re.compile(r"[ao]bliterat|uncensor|decensor|nsfw|lewd|erotic|unaligned|jailbr[eo]a?k|heretic|unchained|no.?refusal", re.I)
# Words that make a Hugging Face discussion look like a problem report.
PROBLEM = re.compile(r"\b(bug|broken|error|errore|crash|fail|issue|wrong|not work|doesn.?t work|non funziona|loop|garbage|gibberish|"
                     r"tool.?call|template|hallucinat|repeat|infinite|nan|corrupt)", re.I)
VIEWS = {
    "apprezzati": ("Più apprezzati su Hugging Face", "likes"),
    "scaricati": ("Più scaricati su Hugging Face", "downloads"),
    "tendenza": ("In tendenza su Hugging Face", "trendingScore"),
    "ollama": ("Più scaricati su Ollama", None),
    "ollama_nuovi": ("Novità su Ollama", None),
}


def _get(url: str, *, raw=False, timeout=20):
    request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html" if raw else "application/json"})
    with urlopen(request, timeout=timeout) as response:
        body = response.read(8_000_001)
    if len(body) > 8_000_000:
        raise ValueError("Risposta troppo grande")
    return body.decode("utf-8", "replace") if raw else json.loads(body)


def _cached(key, loader):
    with _lock:
        hit = _cache.get(key)
        if hit and time.monotonic() - hit[0] < TTL:
            return hit[1]
    value = loader()
    with _lock:
        _cache[key] = (time.monotonic(), value)
        if len(_cache) > 200:
            _cache.pop(next(iter(_cache)))
    return value


def _number(text: str) -> int | None:
    match = re.match(r"([\d.]+)\s*([KMB]?)", text.strip(), re.I)
    if not match:
        return None
    value = float(match.group(1)) * {"": 1, "K": 1e3, "M": 1e6, "B": 1e9}[match.group(2).upper()]
    return int(value)


def _text(fragment: str) -> str:
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", fragment))).strip()


# --- Ollama library (public pages, parsed) ----------------------------------------

def parse_ollama_library(page: str) -> list[dict]:
    items = []
    for rank, match in enumerate(re.finditer(r'<a href="/library/([a-z0-9._-]+)" class="group w-full(.*?)</a>', page, re.S), start=1):
        name, body = match.group(1), match.group(2)
        description = re.search(r'<p class="max-w-lg[^"]*">(.*?)</p>', body, re.S)
        spans = [_text(s) for s in re.findall(r'<span\s+class="inline-flex[^"]*">(.*?)</span>', body, re.S)]
        info = _text(body[body.rfind("text-neutral-500"):]) if "text-neutral-500" in body else ""
        pulls = re.search(r"([\d.]+[KMB]?)\s*Pulls", info)
        updated = re.search(r"Updated\s+(.+?)$", info)
        items.append({
            "id": "ollama:" + name, "source": "ollama", "name": name, "rank": rank,
            "description": _text(description.group(1)) if description else "",
            "capabilities": [s for s in spans if not re.fullmatch(r"[\d.x]+[bmk]", s, re.I) and s != "e2b"],
            "sizes": [s for s in spans if re.fullmatch(r"[\d.x]+[bmk]|e\d+b", s, re.I)],
            "pulls": _number(pulls.group(1)) if pulls else None,
            "updated": updated.group(1).strip() if updated else None,
            "url": "https://ollama.com/library/" + name,
        })
    return items


def parse_ollama_tags(page: str, name: str) -> list[dict]:
    rows, seen = [], set()
    for tag in re.findall(r'href="/library/(' + re.escape(name) + r':[A-Za-z0-9._-]+)"', page):
        if tag in seen:
            continue
        seen.add(tag)
        after = page[page.find('href="/library/' + tag + '"'):][:1500]
        size = re.search(r"(\d+(?:\.\d+)?)\s*(GB|MB)", after)
        rows.append({"model": tag, "size_bytes": int(float(size.group(1)) * (1e9 if size.group(2) == "GB" else 1e6)) if size else None})
    return rows


def ollama_library(sort: str = "popular") -> list[dict]:
    return _cached(("ollama", sort), lambda: parse_ollama_library(_get("https://ollama.com/library?sort=" + sort, raw=True)))


def ollama_tags(name: str) -> list[dict]:
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,80}", name):
        raise ValueError("Nome modello Ollama non valido.")
    return _cached(("ollama-tags", name), lambda: parse_ollama_tags(_get("https://ollama.com/library/" + name + "/tags", raw=True), name))


# --- Hugging Face Hub (public API) -------------------------------------------------

def _hf_row(model: dict) -> dict:
    tags = [t for t in model.get("tags", []) if isinstance(t, str)]
    gguf = model.get("gguf") if isinstance(model.get("gguf"), dict) else {}
    template = gguf.get("chat_template") or ""
    licence = next((t.split(":", 1)[1] for t in tags if t.startswith("license:")), None)
    languages = [t for t in tags if re.fullmatch(r"[a-z]{2}", t)]
    base = next((t.split(":", 1)[1] for t in tags if t.startswith("base_model:") and t.count(":") == 1), None)
    return {
        "id": "hf:" + model["id"], "source": "huggingface", "name": model["id"],
        "likes": model.get("likes"), "downloads": model.get("downloads"), "trending": model.get("trendingScore"),
        "updated": (model.get("lastModified") or model.get("createdAt") or "")[:10] or None,
        "licence": licence, "languages": languages, "italian": "it" in languages,
        "tools": "tool-calling" in tags or "tools" in template,
        "vision": any(t in tags for t in ("image-text-to-text", "vision")),
        "parameters": gguf.get("total"), "context": gguf.get("context_length"), "base_model": base,
        "url": "https://huggingface.co/" + model["id"],
    }


def hf_models(sort: str = "likes", search: str = "") -> list[dict]:
    params = [("filter", "gguf"), ("pipeline_tag", "text-generation"), ("sort", sort), ("limit", "60"),
              ("expand[]", "gguf"), ("expand[]", "likes"), ("expand[]", "downloads"), ("expand[]", "trendingScore"),
              ("expand[]", "tags"), ("expand[]", "lastModified")]
    if search:
        params.append(("search", search[:80]))
    url = "https://huggingface.co/api/models?" + urlencode(params)
    return _cached(("hf", sort, search), lambda: [_hf_row(m) for m in _get(url) if isinstance(m, dict) and m.get("id")])


def openrouter_ids() -> set[str]:
    def load():
        data = _get("https://openrouter.ai/api/v1/models").get("data", [])
        return {str(m["hugging_face_id"]).lower() for m in data if isinstance(m, dict) and m.get("hugging_face_id")}
    return _cached(("openrouter",), load)


def problem_reports(discussions: list[dict]) -> list[dict]:
    return [{"title": d.get("title", "")[:140], "date": (d.get("createdAt") or "")[:10], "comments": d.get("numComments"),
             "status": d.get("status"), "url": d.get("url")}
            for d in discussions if not d.get("isPullRequest") and PROBLEM.search(d.get("title") or "")]


def hf_details(repo: str) -> dict:
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,96}/[A-Za-z0-9._-]{1,96}", repo):
        raise ValueError("Repository Hugging Face non valido.")

    def load():
        model = _get("https://huggingface.co/api/models/" + quote(repo) + "?blobs=true")
        files = [{"file": s["rfilename"], "size_bytes": s.get("size"),
                  "quant": (re.search(r"[-.]((?:IQ|Q|BF|F)[0-9A-Z_]+)\.gguf$", s["rfilename"], re.I) or [None, None])[1]}
                 for s in model.get("siblings", []) if s.get("rfilename", "").endswith(".gguf") and "/" not in s["rfilename"]]
        try:
            raw = _get("https://huggingface.co/api/models/" + quote(repo) + "/discussions").get("discussions", [])
            discussions = [{**d, "url": "https://huggingface.co/" + repo + "/discussions/" + str(d.get("num"))} for d in raw]
        except Exception:
            discussions = []
        row = _hf_row({**model, "gguf": model.get("gguf")})
        base = row["base_model"]
        community = None
        if base:
            try:
                source = _get("https://huggingface.co/api/models/" + quote(base))
                community = {"model": base, "likes": source.get("likes"), "downloads": source.get("downloads"),
                             "url": "https://huggingface.co/" + base}
            except Exception:
                community = None
        try:
            served = (base or repo).lower() in openrouter_ids()
        except Exception:
            served = None
        return {**row, "files": [f for f in files if f["quant"]],
                "open_discussions": sum(1 for d in discussions if not d.get("isPullRequest") and d.get("status") == "open"),
                "problem_reports": problem_reports(discussions)[:8], "base_community": community, "on_openrouter": served}
    return _cached(("hf-details", repo), load)


# --- the combined view ----------------------------------------------------------------

def catalog(view: str = "apprezzati", search: str = "", *, include_unfiltered=False) -> dict:
    if view not in VIEWS:
        raise ValueError("Vista del catalogo sconosciuta.")
    label, sort = VIEWS[view]
    errors = []
    if view.startswith("ollama"):
        items = ollama_library("newest" if view == "ollama_nuovi" else "popular")
        if search:
            needle = search.lower()
            items = [i for i in items if needle in i["name"].lower() or needle in i["description"].lower()]
        for item in items:
            item["tools"] = "tools" in item["capabilities"]
            item["vision"] = "vision" in item["capabilities"]
    else:
        items = hf_models(sort, search)
        try:
            served = openrouter_ids()
            for item in items:
                item["on_openrouter"] = (item.get("base_model") or item["name"]).lower() in served
        except Exception:
            errors.append("OpenRouter non raggiungibile: manca il dato 'servito anche online'.")
    hidden = 0
    if not include_unfiltered:
        kept = [i for i in items if not UNFILTERED.search(i["name"])]
        hidden = len(items) - len(kept)
        items = kept
    return {"view": view, "label": label, "items": items[:60], "hidden_unfiltered": hidden, "errors": errors,
            "sources": "Dati pubblici di Ollama, Hugging Face e OpenRouter, aggiornati al massimo ogni 6 ore."}
