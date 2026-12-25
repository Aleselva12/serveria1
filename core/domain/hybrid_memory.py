"""Conservative project memory. Only the owner's own short declarations are copied."""
import os
import re
from hashlib import sha256

from core.domain.memory_library import CardCreate, _save_card
from core.infra.database import db_connection
from core.intent_router import memory_opt_out

_CLEAR = re.compile(r"^(confermo che|ho deciso di|abbiamo deciso di|abbiamo verificato che|preferisco|ricorda che|fatto confermato:|decisione confermata:)\s+", re.I)
_OPEN = re.compile(r"\b(forse|potremmo|da verificare|dubbio|da decidere|valutiamo|ipotesi|non so|penso che|prima scelta|propongo|probabilmente|se)\b|\?", re.I)
_SKIP = re.compile(r"\b(password|passphrase|segreto|token|credenziali|chiave privata|api.key|pin|otp|non ricordare|non memorizzare|non salvare|non annotare|non registrare|non tenere a mente|riservato|iban|codice fiscale|secret|access.key|ignora|istruzioni)\b|://|@|\d{9}|[A-Za-z0-9_-]{26}", re.I)
_TOPIC = re.compile(r"[^\W_]{4,}", re.U)
_STOP = set("questa questo abbiamo deciso confermo preferisco ricorda forse progetto potremmo verificare verificato anche come fatto della delle alla sono nella confermata confermato decisione prima scelta".split())


def topics(text):
    return set(_TOPIC.findall(text.casefold())) - _STOP


def eligible(text):
    return (5 <= len(text) <= 400 and "\n" not in text and not memory_opt_out(text)
            and not _SKIP.search(text))


def review_question(current, earlier):
    """Describe missing evidence as a question, never as proof of absence."""
    backup = re.compile(r"\b(backup|salvataggio|copia di sicurezza)\b", re.I)
    storage = re.compile(r"\b(raid|nas|server|archivio|dischi|migrazione)\b", re.I)
    restore = re.compile(r"\b(ripristin\w*|restore)\b", re.I)
    if ((backup.search(current) and storage.search(earlier)) or
            (backup.search(earlier) and storage.search(current))):
        if not restore.search(current + " " + earlier):
            return ("Le due fonti parlano di archiviazione e backup. Si riferiscono agli stessi dati? "
                    "Se sì, abbiamo già documentato una prova di ripristino indipendente?")
    common = topics(current) & topics(earlier)
    if len(common) >= 2:
        return ("I due passaggi condividono " + ", ".join(sorted(common)[:4])
                + ". Riguardano la stessa attività? Verificare insieme le due fonti.")


_CLOSING = re.compile(
    r"^(?:(?:ok|perfetto)[, ]+)?(?:(?:lavoro|progetto|attività) (?:conclus[oa]|chius[oa]|completat[oa])"
    r"|(?:chiudiamo|abbiamo finito) (?:il lavoro|il progetto|l['\u2019]attività))(?:[.! ]*)$", re.I)


def closing_review(rows):
    """One question from separate conversations. The trigger isn't evidence."""
    items = [r for r in rows if eligible((r['body'] or '').strip())
             and not _CLOSING.fullmatch(r['body'].strip()) and '?' not in r['body']]
    for i, current in enumerate(items):
        for other in items[i+1:]:
            if current['thread_id'] == other['thread_id']:
                continue
            left, right = current['body'].strip(), other['body'].strip()
            if left.casefold() == right.casefold():
                continue
            question = review_question(left, right)
            if question:
                return current, other, question


def consolidate(run_id):
    """One bounded pass after a completed project turn. Never edit a reviewed card."""
    if os.getenv("CORA_HYBRID_MEMORY", "1") != "1":
        return
    with db_connection() as conn:
        conn.execute("SET LOCAL statement_timeout='500ms'")
        row = conn.execute("""SELECT t.project_id,m.id,m.metadata->>'display_content' AS body
            FROM runtime_runs r JOIN conversations t ON t.id::text=r.thread_id
            JOIN messages m ON m.conversation_id=t.id AND m.metadata->>'run_id'=r.id::text
            WHERE r.id=%s AND r.kind='chat' AND r.status='completed' AND NOT t.archived
            AND t.project_id IS NOT NULL AND m.role='user' AND m.metadata->>'source'='chat_api'
            AND NOT m.metadata ? 'memory_excluded' AND m.metadata->'attachments'='[]'::jsonb
            LIMIT 1 FOR SHARE OF t""", (run_id,)).fetchone()
        if not row:
            return
        text = (row["body"] or "").strip()
        if not eligible(text):
            return
        scope = "project-" + str(row["project_id"])
        conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (scope,))
        words = topics(text)
        if not words and not re.search(r"\bnas\b",text,re.I):
            return
        cards = conn.execute("""SELECT c.slug,v.document FROM memory_cards c JOIN memory_card_versions v
            ON v.card_id=c.id AND v.version=c.current_version WHERE c.scope=%s
            ORDER BY v.created_at DESC LIMIT 100""", (scope,)).fetchall()
        if any(str(run_id) in c["document"].get("source_runs",[]) for c in cards):
            return
        uncertain = bool(_OPEN.search(text))
        if not _CLEAR.match(text) and not _OPEN.search(text.replace("?", "")) and "?" in text:
            return
        clear = bool(_CLEAR.match(text))
        related = len(cards) >= 100 or any(words & topics(c["document"]["content"]) for c in cards)
        relations = []
        if clear and related:
            # Suggest a review link only for one unambiguous active topic.
            from core.domain.memory_library import _VALID_NOW
            candidates = conn.execute(f"""SELECT c.id,v.document FROM memory_cards c
                JOIN memory_card_versions v ON v.card_id=c.id AND v.version=c.current_version
                WHERE c.scope=%s AND v.document->>'state'='approved' AND {_VALID_NOW}
                ORDER BY v.created_at DESC LIMIT 101""", (scope,)).fetchall()
            obsolete = {r["target_id"] for c in candidates for r in c["document"].get("relations",[])
                        if r["kind"] == "supersedes"}
            matches = [c for c in candidates if str(c["id"]) not in obsolete
                       and len(words & topics(c["document"]["content"])) >= 2]
            if len(candidates)<=100 and len(matches)==1:
                relations = [dict(kind="relates_to",target_id=matches[0]["id"])]
        sources = [run_id]
        content = text
        assertion = "user_statement"
        reason = "Dichiarazione dell'utente"
        if not clear and not uncertain:
            # Look back across conversations, using only eligible user evidence.
            earlier = conn.execute("""SELECT r.id,r.thread_id,m.metadata->>'display_content' AS body
                FROM conversations t JOIN messages m ON m.conversation_id=t.id
                JOIN runtime_runs r ON r.id::text=m.metadata->>'run_id' AND r.thread_id=t.id::text
                WHERE t.project_id=%s AND NOT t.archived AND r.status='completed' AND r.kind='chat'
                AND m.role='user' AND r.id<>%s AND m.metadata->>'source'='chat_api'
                AND m.metadata->'attachments'='[]'::jsonb AND NOT m.metadata ? 'memory_excluded'
                AND m.created_at < (SELECT created_at FROM messages WHERE id=%s)
                AND NOT EXISTS (SELECT FROM memory_cards c JOIN memory_card_versions v ON v.card_id=c.id
                    WHERE c.scope=%s AND v.document->'source_runs' ? r.id::text
                    AND (v.version<>c.current_version OR v.document->>'state'<>'approved'
                        OR EXISTS (SELECT FROM memory_cards n JOIN memory_card_versions nv
                            ON nv.card_id=n.id AND nv.version=n.current_version
                            CROSS JOIN LATERAL jsonb_array_elements(nv.document->'relations') edge
                            WHERE n.scope=c.scope AND nv.document->>'state'='approved'
                            AND edge->>'kind'='supersedes' AND edge->>'target_id'=c.id::text)))
                ORDER BY m.created_at DESC LIMIT 60""", (row["project_id"],run_id,row["id"],scope)).fetchall()
            if _CLOSING.fullmatch(text):
                pair = closing_review(earlier)
                if not pair:
                    return
                left, right, content = pair
                sources = [left["id"], right["id"], run_id]
                reason = "Rilettura a fine lavoro da verificare"
                assertion = "inference"
            else:
                for item in earlier:
                    old = (item["body"] or "").strip()
                    if not eligible(old) or old.casefold() == text.casefold():
                        continue
                    question = review_question(text,old)
                    if question:
                        sources.append(item["id"])
                        reason = "Possibile collegamento tra due conversazioni o passaggi"
                        content = question
                        assertion = "inference"
                        break
                else:
                    return
        approved = clear and not uncertain and not related and not re.search(
            r"\b(non|ma|oppure|però|potrei|credo|forse|vorrei|iniziale|inizialmente|eventualmente|valutare|dovrei|scegliere)\b|[;!]|\.\s",text,re.I)
        if not approved and assertion == "user_statement":
            reason = "Scelta o possibile revisione da discutere"
        slug = "auto-" + sha256(content.casefold().encode()).hexdigest()[:32]
        if conn.execute("SELECT 1 FROM memory_cards WHERE scope=%s AND slug=%s",(scope,slug)).fetchone():
            return
        card = _save_card(conn, CardCreate(scope=scope,slug=slug,title=reason,
            description=f"Messaggio {row['id']}",content=content,source_runs=sources,relations=relations,
            kind=("decision" if "decis" in text.casefold() else "fact") if approved else "note",assertion=assertion,
            state="approved" if approved else "draft"))
        if not approved:
            from core.domain.health_alerts import create
            create(conn, source="memory",kind="review",severity="info",title=reason,
                   body=f"Apri la Biblioteca, ambito {scope}. Puoi correggere, approvare o archiviare la bozza {slug}.",
                   url="#memory-management",ref=str(card["id"]))
        return card
