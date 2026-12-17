"""Repeatable calibration of card recall and intent routing on the installed Cora.

Run inside the API container, which has the database, Ollama and the configured model:

    docker compose exec -T api python deploy/memory_calibration.py - < domande.json

The question file stays with the owner, outside the repository, because it names
private cards. Format (every key optional):

    {"cards": [{"q": "a che ora parte il backup?", "want": "orari-fissi"}],
     "unrelated": ["come si fa la carbonara?"],
     "intents": {"calendar": ["che impegni ho giovedì?"]}}

Without "intents" the generic Italian set below is used. The script only reads:
it never changes cards, thresholds or configuration. Use the threshold sweep to
choose values for CORA_EMBEDDING_*_THRESHOLD or the profile in core/domain/embeddings.py.
"""
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

INTENTS = {
    "memory": ["Quale prezzo avevamo concordato col cliente di Scalea?", "Ricordi cosa avevamo deciso sul NAS?",
               "Come avevamo sistemato il problema dei backup?", "Cosa ci eravamo detti con il Lido Nettuno?",
               "Riprendi le condizioni pattuite col fornitore", "Qual era lo sconto che avevamo stabilito?"],
    "calendar": ["Che impegni ho giovedì?", "Fissami un appuntamento venerdì alle 10", "Sono libero domani pomeriggio?",
                 "Quando ho la visita dal medico?", "Sposta la riunione di lunedì", "Cosa devo fare domani?"],
    "email": ["Ci sono mail nuove dal commercialista?", "Scrivi una risposta al cliente che chiede il listino",
              "Riassumi la posta di oggi", "Mandami il riepilogo delle email", "Il corriere mi ha scritto?",
              "Inoltra la fattura all'ufficio"],
    "audio": ["Trascrivi questo audio", "Fai un riassunto del vocale", "Converti la registrazione in testo",
              "Cosa dice il messaggio vocale?"],
    "files_research": ["Trova il file del contratto", "Cerca il pdf del listino nelle cartelle",
                       "Dov'è salvato il documento delle ferie?", "Apri la cartella dei preventivi"],
    "programming": ["Il test di python fallisce, sistemalo", "Scrivi una funzione che ordina una lista",
                    "C'è un bug nel frontend", "Rifattorizza questo modulo"],
    "system": ["Quanta RAM è libera?", "Come sta la GPU?", "La temperatura del server è alta?", "Quanto disco rimane?",
               "I container sono tutti attivi?", "Quanto consuma la scheda video?"],
    "none": ["Scrivimi una poesia sul mare", "Come si fa la carbonara?", "Quanto fa 15 per 7?",
             "Traduci buongiorno in inglese", "Spiegami cos'è un buco nero", "Dammi un nome per un gatto",
             "Chi ha vinto i mondiali del 2006?", "Suggeriscimi un film", "Cos'è python?",
             "Che tempo fa domani a Cosenza?", "Ciao come stai?", "Quanti giorni ha febbraio?"],
}


def _cosine(a, b):
    norm = math.sqrt(sum(x * x for x in a) * sum(y * y for y in b))
    return sum(x * y for x, y in zip(a, b, strict=True)) / norm if norm else -1.0


def _visible_cards():
    from core.domain.context_memory import scopes
    from core.domain.memory_library import _VALID_NOW
    from core.infra.database import db_connection

    with db_connection() as conn:
        return conn.execute(f"""SELECT 'card:'||c.id AS ref, c.slug, s.embedding::text AS embedding,
              COALESCE((v.document->>'pinned')::boolean, false) AS pinned
            FROM memory_cards c JOIN memory_card_versions v ON v.card_id=c.id AND v.version=c.current_version
            LEFT JOIN memory_card_search s ON s.card_id=c.id AND s.version=v.version
            WHERE c.scope=ANY(%s) AND v.document->>'state'='approved' AND {_VALID_NOW}""", (scopes(),)).fetchall()


def cards_report(cases, unrelated):
    from core.domain.context_memory import search
    from core.domain.embeddings import EMBEDDING_MODEL, QUERY_TIMEOUT_SECONDS, embed_text, similarity_profile

    visible = _visible_cards()
    pinned = {row["slug"] for row in visible if row["pinned"]}
    # Pinned cards are in every prompt and never searched: their questions count as answered.
    cards = [row for row in visible if not row["pinned"]]
    cases = [c for c in cases if c["want"] not in pinned]
    vectors = {row["slug"]: json.loads(row["embedding"]) for row in cards if row["embedding"]}
    slug_of = {row["ref"]: row["slug"] for row in cards}
    rows = []
    for question, want in [(c["q"], c["want"]) for c in cases] + [(q, None) for q in unrelated]:
        found = [slug_of.get(item["ref"], item["ref"]) for item in search(question, cards_only=True)]
        vector, _ = embed_text(question, timeout=max(5.0, QUERY_TIMEOUT_SECONDS))
        ranked = sorted(((_cosine(vector, v), slug) for slug, v in vectors.items()), reverse=True) if vector else []
        rows.append({"q": question, "want": want, "found": found, "top": ranked[:2]})
    positives = [r for r in rows if r["want"]]
    negatives = [r for r in rows if not r["want"]]
    report = {
        "model": EMBEDDING_MODEL, "card_threshold": similarity_profile()["card"],
        "cards_indexed": len(vectors), "cards_searchable": len(cards), "pinned": sorted(pinned),
        "found_right": sum(r["want"] in r["found"] for r in positives), "questions": len(positives),
        "unrelated_with_results": sum(bool(r["found"]) for r in negatives), "unrelated": len(negatives),
        "top1_right": sum(bool(r["top"]) and r["top"][0][1] == r["want"] for r in positives),
        "sweep": [],
    }
    for step in range(30, 82, 2):
        threshold = step / 100
        report["sweep"].append({"threshold": threshold,
            "right": sum(bool(r["top"]) and r["top"][0][1] == r["want"] and r["top"][0][0] >= threshold for r in positives),
            "unrelated": sum(bool(r["top"]) and r["top"][0][0] >= threshold for r in negatives)})
    report["misses"] = [{"q": r["q"], "want": r["want"], "found": r["found"],
                         "top": [(slug, round(score, 3)) for score, slug in r["top"]]}
                        for r in rows if (r["want"] and r["want"] not in r["found"]) or (not r["want"] and r["found"])]
    return report


def intents_report(intents):
    from core.domain.embeddings import embed_batch, similarity_profile
    from core.intent_router import EXAMPLES

    labels = list(EXAMPLES)
    examples = embed_batch([s for label in labels for s in EXAMPLES[label]], timeout=60)
    if not all(examples):
        return {"status": "embedding_unavailable"}
    it = iter(examples)
    index = {label: [next(it) for _ in EXAMPLES[label]] for label in labels}
    questions = [(label, q) for label, items in intents.items() for q in items]
    vectors = embed_batch([q for _, q in questions], timeout=60)
    scored = []
    for (label, _), vector in zip(questions, vectors, strict=True):
        ranked = sorted(((max(_cosine(vector, v) for v in group), key) for key, group in index.items()), reverse=True)
        scored.append((label, ranked[0][1], ranked[0][0], ranked[0][0] - ranked[1][0]))
    profile = similarity_profile()

    def outcome(threshold, margin):
        fired = [s for s in scored if s[1] != "none" and s[2] >= threshold and s[3] >= margin]
        right = sum(s[0] == s[1] for s in fired)
        return {"threshold": threshold, "margin": margin, "right": right, "wrong": len(fired) - right}

    return {"current": outcome(profile["intent"], profile["margin"]),
            "questions": sum(1 for s in scored if s[0] != "none"),
            "sweep": [outcome(step / 100, margin) for step in range(40, 82, 2) for margin in (0.0, 0.02, 0.045)]}


def main(argv):
    data = json.load(sys.stdin) if len(argv) > 1 and argv[1] == "-" else (json.load(open(argv[1])) if len(argv) > 1 else {})
    result = {"intents": intents_report(data.get("intents") or INTENTS)}
    if data.get("cards"):
        result["cards"] = cards_report(data["cards"], data.get("unrelated", []))
    print(json.dumps(result, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main(sys.argv)
