"""Restricted research step. The model selects evidence, never paths or actions."""

import hashlib
import re
from pathlib import Path

from core.permissions import require_permission


def source(path):
    from search_agent.search_tools import MAX_FILE_BYTES, _read_document, _safe_path

    require_permission("local_research_agent", "read_document")
    if (
        not path
        or any(ord(c) < 32 for c in path)
        or any(p.startswith(".") for p in Path(path).parts)
        or Path(path).suffix.lower() not in {".txt", ".md", ".pdf", ".docx"}
    ):
        raise ValueError("Documento non supportato")
    file = _safe_path(path)
    if not file.is_file() or file.stat().st_size > MAX_FILE_BYTES:
        raise ValueError("Documento non disponibile")
    digest = hashlib.sha256(file.read_bytes()).hexdigest()
    text = _read_document(file)
    if hashlib.sha256(_safe_path(path).read_bytes()).hexdigest() != digest:
        raise ValueError("Documento cambiato")
    if not text.strip() or len(text) > 12000 or "TESTO TRONCATO PER LIMITE" in text:
        raise ValueError("Servono da 1 a 12000 caratteri di testo")
    return digest, [s.strip() for s in re.split(r"\n+|(?<=[.!?])\s+", text) if s.strip()]


def research(objective, passages, infer):
    data = {str(i): p for i, p in enumerate(passages, 1)}
    answer, model = infer(
        "research",
        "Seleziona da 1 a 4 passaggi pertinenti all’obiettivo. Restituisci solo JSON "
        '{"ids":[1,2]} con numeri interi esistenti. Se mancano prove restituisci {"ids":[]}.',
        {"obiettivo": objective, "passaggi": data},
    )
    ids = answer.get("ids")
    if (
        not isinstance(ids, list)
        or not 1 <= len(ids) <= 4
        or any(type(i) is not int or str(i) not in data for i in ids)
    ):
        raise ValueError("Riferimenti non verificabili")
    return list(dict.fromkeys(ids)), model
