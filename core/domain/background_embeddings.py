"""Recoverable indexing backlog in PostgreSQL. Text persistence never waits for Ollama."""
import os
import threading
import time

from pgvector import Vector

from core.domain.embeddings import EMBEDDING_MODEL, embed_batch
from core.infra.database import db_connection
from core.runtime import runtime

# A failed embedding (Ollama busy, stopped or slow) is retried later instead of
# being marked as done: before, one transient error excluded a row for good.
MAX_EMBEDDING_ATTEMPTS = 5
# Wait after the 1st, 2nd, 3rd and 4th failure; the 5th failure stops retrying.
RETRY_SECONDS = (60, 600, 3600, 6 * 3600)
_PENDING = f"""embedding IS NULL
    AND COALESCE((metadata->>'embedding_attempts')::int, 0) < {MAX_EMBEDDING_ATTEMPTS}
    AND COALESCE((metadata->>'embedding_retry_at')::timestamptz, '-infinity'::timestamptz) <= NOW()"""
_CLEAR_RETRY = "metadata=COALESCE(metadata,'{}'::jsonb)-'embedding_attempts'-'embedding_retry_at'"


def _retry_delay(previous_attempts):
    return RETRY_SECONDS[min(int(previous_attempts or 0), len(RETRY_SECONDS) - 1)]


def _record_failure(conn, table, row, guard=""):
    conn.execute(f"""UPDATE {table} SET embedding_model=NULL,embedding_dimensions=NULL,
        metadata=COALESCE(metadata,'{{}}'::jsonb) || jsonb_build_object(
            'embedding_attempts', COALESCE((metadata->>'embedding_attempts')::int, 0) + 1,
            'embedding_retry_at', NOW() + %s * INTERVAL '1 second')
        WHERE id=%s AND embedding IS NULL{guard}""",
        (_retry_delay(row.get("attempts")), row["id"], *([row["version"]] if guard else [])))


_stop = threading.Event()
_worker = None
_worker_lock = threading.Lock()


def index_cards():
    """Only invoked by the idle worker. Never use a stale revision in retrieval."""
    from core.domain.memory_library import _VALID_NOW

    with db_connection() as conn:
        rows = conn.execute(f"""SELECT c.id, v.version, left(concat_ws(' ',v.document->>'title',
                  v.document->>'description',v.document->>'content'),1600) AS content
            FROM memory_cards c JOIN memory_card_versions v ON v.card_id=c.id AND v.version=c.current_version
            LEFT JOIN memory_card_search s ON s.card_id=c.id
            WHERE v.document->>'state'='approved' AND {_VALID_NOW}
              AND (s.card_id IS NULL OR s.version<>v.version OR s.embedding_model<>%s
                   OR (s.embedding IS NULL AND s.retry_at<=now()))
            ORDER BY v.created_at DESC LIMIT 2""", (EMBEDDING_MODEL,)).fetchall()
    if not rows:
        return False
    vectors = embed_batch([row["content"] for row in rows])
    if _stop.is_set():
        return False
    with db_connection() as conn:
        for row, vector in zip(rows, vectors, strict=True):
            conn.execute("""INSERT INTO memory_card_search
                (card_id,version,embedding_model,embedding,embedding_dimensions,retry_at)
                SELECT id,current_version,%s,%s,%s,NOW()+INTERVAL '10 minutes'
                FROM memory_cards WHERE id=%s AND current_version=%s
                ON CONFLICT (card_id) DO UPDATE SET version=excluded.version,
                embedding_model=excluded.embedding_model, embedding=excluded.embedding,
                embedding_dimensions=excluded.embedding_dimensions,retry_at=excluded.retry_at""",
                (EMBEDDING_MODEL, Vector(vector) if vector else None, len(vector) if vector else None,
                 row["id"], row["version"]))
    return True


def index_pending_once():
    # Only borrow the model slot when no foreground run is queued/running.
    with runtime.lock:
        if runtime.closed or runtime.snapshot() or time.monotonic()-runtime.last_foreground < float(os.getenv("CORA_BACKGROUND_IDLE_SECONDS", "15")) or not runtime.slot.acquire(blocking=False): return False
    try:
        from core.context_budget import ContextDeferred, prepare_context
        with db_connection() as conn:
            job = conn.execute("SELECT * FROM context_jobs ORDER BY updated_at LIMIT 1").fetchone()
        if job:
            try:
                prepare_context(str(job["conversation_id"]), should_yield=lambda: _stop.is_set() or bool(runtime.snapshot()))
            except ContextDeferred:
                return False
            with db_connection() as conn:
                conn.execute("DELETE FROM context_jobs WHERE conversation_id=%s AND updated_at=%s", (job["conversation_id"],job["updated_at"]))
            return True
        if not EMBEDDING_MODEL: return False
        with db_connection() as conn:
            memories = conn.execute(f"""SELECT id,content,version,metadata->>'embedding_attempts' AS attempts
                FROM memories WHERE {_PENDING}
                AND (expires_at IS NULL OR expires_at>NOW()) ORDER BY updated_at LIMIT 2""").fetchall()
        if memories:
            vectors = embed_batch([row['content'] for row in memories])
            if _stop.is_set(): return False
            with db_connection() as conn:
                for row, vector in zip(memories, vectors, strict=False):
                    if not vector:
                        _record_failure(conn, "memories", row, guard=" AND version=%s")
                        continue
                    conn.execute(f"""UPDATE memories SET embedding=%s,embedding_model=%s,embedding_dimensions=%s,{_CLEAR_RETRY}
                        WHERE id=%s AND version=%s AND embedding IS NULL""",
                        (Vector(vector),EMBEDDING_MODEL,len(vector),row['id'],row['version']))
            return True
        with db_connection() as conn:
            rows = conn.execute(f"""SELECT id,content,metadata->>'embedding_attempts' AS attempts FROM messages
                WHERE {_PENDING} ORDER BY created_at LIMIT %s""", (max(1,min(8,int(os.getenv("CORA_EMBEDDING_BATCH_SIZE", "2")))),)).fetchall()
        if not rows: return index_cards()
        started = time.perf_counter()
        vectors = embed_batch([row["content"] for row in rows])
        if _stop.is_set(): return False
        with db_connection() as conn:
            for row, vector in zip(rows, vectors, strict=False):
                if not vector:
                    _record_failure(conn, "messages", row)
                    continue
                conn.execute(f"UPDATE messages SET embedding=%s,embedding_model=%s,embedding_dimensions=%s,{_CLEAR_RETRY} WHERE id=%s AND embedding IS NULL",
                    (Vector(vector), EMBEDDING_MODEL, len(vector), row["id"]))
        from core.infra.logging import log_event
        log_event("message_indexing", component="embedding_worker", duration_ms=round((time.perf_counter()-started)*1000,2), status="ok" if all(vectors) else "error", data={"message_count":len(rows)})
        return True
    finally:
        runtime.slot.release()


def _loop():
    while not _stop.is_set():
        try:
            worked = index_pending_once()
        except Exception as error:
            # Keep the queue recoverable, but expose the failure type as metadata.
            try:
                from core.infra.logging import log_event
                log_event("background_indexing", component="embedding_worker",
                          status="error", data={"error_type": type(error).__name__})
            except Exception:
                pass  # Diagnostics are best-effort; never stop the indexing thread.
            worked = False
        _stop.wait(.2 if worked else 3)


def start():
    global _worker
    with _worker_lock:
        if _worker is not None and _worker.is_alive():
            return
        _stop.clear()
        _worker = threading.Thread(target=_loop, daemon=True, name="cora-embeddings")
        _worker.start()


def stop():
    _stop.set()
    if _worker: _worker.join(timeout=1)
