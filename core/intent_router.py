"""Small local intent router. No generative model calls or per-user vector index."""
import math
import os
import re
import threading
import time

from core.context_pages import page_by_id

EXAMPLES = {
    "memory": ("Quali condizioni erano state pattuite con il cliente?", "Riprendiamo quanto stabilito insieme in passato",
               "Come avevamo risolto questo problema l'ultima volta?"),
    "calendar": ("Ho spazio libero per incontrarci lunedì?", "Quando devo andare dal dentista?"),
    "email": ("Controlla se il fornitore mi ha scritto", "Rispondi alla sua richiesta di offerta"),
    "audio": ("Converti in testo ciò che si sente", "Trasforma il vocale in appunti"),
    "files_research": ("Trova il documento salvato sul disco", "Cerca fra le cartelle del progetto"),
    "programming": ("Correggi la funzione Python che fallisce", "Scrivi un test di regressione"),
    "system": ("Verifica lo stato della macchina e i consumi", "Quanto spazio rimane sul disco?"),
    "none": ("Spiegami un concetto generale", "Scrivi una storia di fantasia", "Come si calcola una percentuale?"),
}
_lock = threading.Lock()
_index = {}
_retry_after = 0.0


def cosine(a, b):
    if not a or not b or len(a) != len(b):
        return -1
    norm = math.hypot(*a) * math.hypot(*b)
    return sum(x*y for x, y in zip(a, b, strict=True)) / norm if norm else -1


def classify(vector, index, profile=None):
    from core.domain.embeddings import similarity_profile
    profile = profile or similarity_profile()
    scores = sorted(((max(cosine(vector, v) for v in group), key)
                     for key, group in index.items()), reverse=True)
    if len(scores) < 2:
        return None
    (best, label), (second, _) = scores[:2]
    if label != "none" and best >= profile["intent"] and best - second >= profile["margin"]:
        return label
    return None


def semantic(text):
    global _retry_after
    if time.monotonic() < _retry_after:
        return None, "cooldown"
    from core.domain.embeddings import EMBEDDING_MODEL, QUERY_TIMEOUT_SECONDS, embed_batch, embed_text
    if not EMBEDDING_MODEL:
        return None, "disabled"
    if not _index:
        if not _lock.acquire(blocking=False):
            return None, "warming"
        try:
            if not _index:
                vectors = embed_batch([s for group in EXAMPLES.values() for s in group], timeout=max(5.0, QUERY_TIMEOUT_SECONDS))
                if not all(vectors):
                    _retry_after = time.monotonic() + 60
                    return None, "unavailable"
                it = iter(vectors)
                _index.update({key: [next(it) for _ in group] for key, group in EXAMPLES.items()})
        finally:
            _lock.release()
    vector, _ = embed_text(text[:600].strip(), cached=True, timeout=QUERY_TIMEOUT_SECONDS)
    if not vector:
        _retry_after = time.monotonic() + 60
        return None, "unavailable"
    return classify(vector, _index), "semantic"


def memory_opt_out(text):
    clean = " ".join(re.findall(r"\w+", text.casefold()))
    return bool(re.search(r"\b(?:non usare|ignora|senza|non consultare|non utilizzare) (?:la |le |i |il )?(?:mia |mie |miei |mio )?(?:memoria|memorie|ricordi|profilo)\b", clean))


def enrich(text, selected):
    """Preserve explicit routes. Inferred memory grants only the read tool."""
    clean = " ".join(re.findall(r"\w+", text.casefold()))
    ids = {p.id for p in selected}
    if memory_opt_out(text):
        return [p for p in selected if p.id != "memory"], "off"
    if (os.getenv("CORA_SMART_CONTEXT", "1") == "0" or len(clean.split()) < 2
            or "owner_context" in ids):
        return selected, "off"
    if "email" in ids and "calendar" in ids and not re.search(
            r"\b(?:calendario|agenda|appuntament[oi]|event[oi]|impegni|incontro|riunione)\b", clean):
        selected = [p for p in selected if p.id != "calendar"]
        ids.discard("calendar")
    if re.search(r"\bmemoria (?:ram|video|gpu|fisica|del server)\b", clean) and not re.search(
            r"\b(?:avevamo|ricord\w+|concordat\w+|deciso|memorizza)\b", clean):
        return [p for p in selected if p.id != "memory"], "hardware"
    if "memory" in ids:
        return selected, "explicit"
    if re.search(r"\b(?:ricordi|dove eravamo rimasti|riprendiamo da dove|a che punto eravamo|avevamo|abbiamo deciso|ultima conversazione|ultima chat|"
                 r"la volta scorsa|(?:prezzo|sconto|condizioni|data).{0,55}(?:concordat\w+|pattuit\w+|di questo cliente))\b", clean):
        label, mode = "memory", "pattern"
    elif len(ids) >= 3:
        return selected, "explicit"
    else:
        label, mode = semantic(text)
    if label and label not in ids and (not ids or label == "memory"):
        page = page_by_id(label)
        if page:
            if label == "memory":
                from dataclasses import replace
                page = replace(page, tools=("recall_memory_tool",), body="Consulta i ricordi pertinenti in sola lettura.")
            return [*selected, page][:3], mode
    return selected, mode
