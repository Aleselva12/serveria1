"""Periodic, NON-DESTRUCTIVE project preflights.

Never write documents, trigger model inference, send mail, mutate calendar data,
run backups or restart services. These checks do not prove end-to-end workflows.
The snapshot is process-local and resets after a backend restart.
"""
from __future__ import annotations

import os
import sys
import threading
from datetime import UTC, datetime

from fastapi import APIRouter

from core import project_contracts
from core.health_catalog import CATALOG

router = APIRouter(prefix="/api/v1", tags=["Project checks"])
_LOCK = threading.RLock()
_STOP = threading.Event()
_THREAD: threading.Thread | None = None
_INTERVAL = 300  # shortest period, kept for the dashboard payload
_TICK = 60  # how often the scheduler looks for due checks
# The periodic monitor adds ~3,000 rows a day. Older results are deleted, except
# each check's latest result and latest pass/fail: release-scoped and manual
# checks may legitimately be older than the window and must not turn "never run".
HEALTH_RETENTION_DAYS = 7
_PRUNE_SECONDS = 6 * 3600
_PRUNE_BATCH = 5000
_last_prune: float | None = None
_LAST: dict | None = None

CHECKS = {key: item["title"] for key,item in CATALOG.items() if item["automated"]}

def _now() -> str:
    return datetime.now(UTC).isoformat()


def _database() -> tuple[str, str]:
    """SELECT 1 without invoking schema setup/migrations."""
    from core.infra.database import DATABASE_URL
    if not DATABASE_URL:
        return "unknown", "Connessione database non configurata"
    import psycopg
    with psycopg.connect(DATABASE_URL, connect_timeout=3, options="-c statement_timeout=5000") as connection:
        if connection.execute("SELECT 1").fetchone()[0] != 1:
            return "fail", "PostgreSQL non risponde alla query di lettura"
    return "pass", "SELECT 1 eseguita; dati e schema applicativo non collaudati"


def _library() -> tuple[str, str]:
    from core.infra.file_paths import knowledge_root
    root = knowledge_root()
    if not root.exists() or not root.is_dir():
        return "fail", "Percorso Libreria IA non disponibile"
    with os.scandir(root) as iterator:
        next(iterator, None)
    return "pass", "Directory leggibile; upload, permessi di scrittura e ripristino non provati"


def _audio() -> tuple[str, str]:
    from core.api.audio_api import audio_status
    result = audio_status()
    if result.get("ready"):
        return "pass", "Motore dichiarato pronto; trascrizione reale non eseguita"
    return "fail", "Motore Audio non pronto; verifica dipendenze e modello locale"


def _ollama() -> tuple[str, str]:
    from core.infra.ollama_transport import get_ollama_base_url, urlopen
    with urlopen(get_ollama_base_url() + "/api/tags", timeout=2) as response:
        if not 200 <= response.status < 300:
            return "fail", "Catalogo Ollama non raggiungibile"
    return "pass", "Catalogo raggiungibile; nessuna inferenza o GPU verificata"



def _word_sample() -> tuple[str, str]:
    """Run a REAL append-only Word transformation on in-memory synthetic data."""
    from io import BytesIO

    from docx import Document

    from core.domain.commercial_word import parse, propose_append

    document = Document()
    for line in ("LIDO TEST", "Interlocutore prova", "21/10/2026", "Nota originale",
                 "---------------------------------------------------------",
                 "HOTEL SECONDO", "Referente", "21/10/2026", "Altro contenuto",
                 "---------------------------------------------------------"):
        document.add_paragraph(line)
    stream = BytesIO()
    document.save(stream)
    source = stream.getvalue()
    blocks = parse(source)
    if len(blocks) != 2:
        return "fail", "Segmentazione Word sintetico non riuscita"
    candidate = propose_append(source, blocks[0], "25/10/2026", "Nuova nota di prova")
    old = [p.text for p in Document(BytesIO(source)).paragraphs]
    new = [p.text for p in Document(BytesIO(candidate)).paragraphs]
    if new != old[:4] + ["25/10/2026", "Nuova nota di prova"] + old[4:]:
        return "fail", "Aggiunta Word sintetica non preserva i paragrafi"
    return "pass", "Aggiunta append-only riuscita in memoria; file reali non testati"


_PROBES = {
    "database": _database, "library": _library, "audio": _audio,
    "ollama": _ollama, "word_sample": _word_sample,
    "chat_contract": project_contracts.chat_contract,
    "orchestrator_v1_contract": project_contracts.orchestrator_v1_contract,
    "audio_word_contract": project_contracts.audio_word_contract,
    "calendar_contract": project_contracts.calendar_contract,
    "worker_contract": project_contracts.worker_contract,
    "immich_e2e": lambda: _service_http("immich"),
    "nextcloud_e2e": lambda: _service_http("nextcloud"),
    "terminal_e2e": lambda: _terminal(),
}
assert set(_PROBES) == set(CHECKS), "Automatic catalog and probe implementations differ"


def _terminal():
    from core.additional_verifications import terminal_health
    return terminal_health()


def _service_http(identifier):
    from core.additional_verifications import service_http
    return service_http(identifier)


def _release() -> str:
    from core.infra.release_identity import revision
    return revision()


def _environment():
    if os.getenv("GITHUB_ACTIONS") == "true":
        return "ci-api"
    return "debian-api" if sys.platform == "linux" and os.getenv("CORA_RUNTIME_MODE") == "server" else "local-api"


def _persist(checks: list[dict]) -> bool:
    """Only the scheduled owner writes; never store user content or stack traces."""
    from core.infra.database import db_connection
    try:
        with db_connection() as conn:
            for entry in checks:
                conn.execute("""INSERT INTO project_health_results
                  (check_id,status,detail,source,environment,commit_sha,duration_ms)
                  VALUES (%s,%s,%s,'periodic',%s,%s,%s)""",
                  (entry["id"],entry["status"],entry["detail"][:240],_environment(),
                   entry.get("commit", ""),entry.get("durationMs",0)))
    except Exception as error:
        from core.infra.logging import report_swallowed_error
        report_swallowed_error("health_results_write", error, component="health_monitor")
        return False
    from core.domain.health_alerts import observe
    observe([{**entry, "at": entry.get("checkedAt")} for entry in checks], "periodic")
    return True


def run_once(*, persist: bool = False, due: set[str] | None = None) -> dict:
    """One bounded cycle of independent probes; each failure identifies a hop.

    `due` limits the cycle to the checks whose period has elapsed; the snapshot
    keeps the latest result of the others.
    """
    global _LAST
    from time import monotonic
    checks = []
    commit = _release()
    for key, probe in _PROBES.items():
        if due is not None and key not in due:
            continue
        start = monotonic()
        try:
            status, detail = probe()
            if status not in {"pass","warn","fail","unknown","skipped"}: raise ValueError("Invalid status")
        except Exception:
            status, detail = "fail", "Controllo non riuscito: verificare il componente " + key
        checks.append({"id":key, "label":CHECKS[key], "status":status,
                       "detail":str(detail)[:240], "checkedAt":_now(),
                       "durationMs":int((monotonic()-start)*1000), "commit":commit, "environment":_environment()})
    stored = _persist(checks) if persist else False
    with _LOCK:
        merged = {c["id"]: c for c in (_LAST or {}).get("checks", [])}
        merged.update({c["id"]: c for c in checks})
        snap = {"checkedAt":_now(), "intervalSeconds":_INTERVAL,
                "scope":"preflight_only", "checks":[merged[k] for k in _PROBES if k in merged],
                "persisted":stored}
        _LAST = snap
    return snap


def due_checks(last_seen: dict, now: datetime | None = None) -> set[str]:
    """Checks whose own period has elapsed since their last periodic result.

    A small margin keeps a check that ran a few seconds early in the previous
    tick from being skipped for a whole extra period.
    """
    now = now or datetime.now(UTC)
    due = set()
    for key in _PROBES:
        interval = CATALOG[key]["intervalSeconds"]
        last = last_seen.get(key)
        if last is None or (now - last).total_seconds() >= interval - _TICK / 2:
            due.add(key)
    return due


def snapshot() -> dict:
    with _LOCK:
        if _LAST is None:
            return {"checkedAt":None,"intervalSeconds":_INTERVAL,
                    "scope":"preflight_only","checks":[],"persisted":False}
        return {**_LAST, "checks":[dict(c) for c in _LAST["checks"]]}


_MEMORY_LAST: dict = {}


def _local_cycle(*, persist=False):
    """Without the database history, keep each check's period in this process."""
    due = due_checks(_MEMORY_LAST)
    if not due:
        return None
    started = datetime.now(UTC)
    result = run_once(persist=persist, due=due)
    _MEMORY_LAST.update(dict.fromkeys(due, started))
    return result


def prune_health_results(conn, days=HEALTH_RETENTION_DAYS, batch=_PRUNE_BATCH) -> int:
    """Delete results older than `days` in bounded batches; return how many went."""
    total = 0
    while True:
        deleted = conn.execute("""DELETE FROM project_health_results WHERE id IN (
            SELECT id FROM project_health_results
            WHERE observed_at < NOW() - make_interval(days => %s)
              AND id NOT IN (SELECT DISTINCT ON (check_id) id FROM project_health_results
                             ORDER BY check_id, observed_at DESC, id DESC)
              AND id NOT IN (SELECT DISTINCT ON (check_id) id FROM project_health_results
                             WHERE status IN ('pass','fail') OR detail LIKE 'Uso reale:%%'
                             ORDER BY check_id, observed_at DESC, id DESC)
            LIMIT %s)""", (days, batch)).rowcount
        total += deleted
        if deleted < batch:
            return total


def _maybe_prune(db):
    global _last_prune
    import time
    now = time.monotonic()
    if _last_prune is not None and now - _last_prune < _PRUNE_SECONDS:
        return
    _last_prune = now
    try:
        removed = prune_health_results(db)
    except Exception as error:
        from core.infra.logging import report_swallowed_error
        report_swallowed_error("health_results_prune", error, component="health_monitor")
        return
    if removed:
        from core.infra.logging import log_event
        log_event("health_results_pruned", component="health_monitor", status="ok",
                  data={"deleted": removed, "retention_days": HEALTH_RETENTION_DAYS})


def _scheduled_cycle():
    """PostgreSQL session advisory lock avoids duplicate checks across API workers."""
    from core.infra.database import DATABASE_URL
    if not DATABASE_URL:
        return _local_cycle()
    try:
        import psycopg
        with psycopg.connect(DATABASE_URL, connect_timeout=3, autocommit=True) as db:
            if not db.execute("SELECT pg_try_advisory_lock(709241009)").fetchone()[0]:
                return None
            try:
                _maybe_prune(db)
                # The advisory lock serializes live calls. Reading each check's
                # last periodic result under that lock also prevents API workers
                # with staggered startup times from executing duplicate cycles.
                try:
                    rows = db.execute("""SELECT check_id, MAX(observed_at) AS last_checked
                      FROM project_health_results WHERE source='periodic'
                      AND check_id = ANY(%s) GROUP BY check_id""", (list(_PROBES),)).fetchall()
                    due = due_checks({row[0]: row[1] for row in rows})
                except Exception:
                    # New schema might not be migrated yet. Try the ordinary
                    # runner, whose persister explicitly reports failure.
                    return _local_cycle(persist=True)
                if not due:
                    return None
                return run_once(persist=True, due=due)
            finally:
                db.execute("SELECT pg_advisory_unlock(709241009)")
    except Exception:
        # Probes stay available, but never claim a durable history.
        return _local_cycle()


def _loop():
    _scheduled_cycle()
    while not _STOP.wait(_TICK):
        _scheduled_cycle()


def start():
    global _THREAD
    with _LOCK:
        if _THREAD is not None and _THREAD.is_alive(): return
        _STOP.clear()
        _THREAD = threading.Thread(target=_loop, name="cora-project-preflight", daemon=True)
        _THREAD.start()


def stop():
    with _LOCK:
        _STOP.set()
        worker = _THREAD
    if worker and worker.is_alive(): worker.join(timeout=3)


def health_dashboard():
    """Single source for every UI: catalog + last evidence + bounded history."""
    from core.infra.database import db_connection
    records = []
    latest_rows = []
    store = "unavailable"
    try:
        # Reading monitoring data must never trigger schema migrations.
        with db_connection(ensure_schema=False) as conn:
            latest_rows = conn.execute("""SELECT DISTINCT ON (check_id)
              check_id,status,detail,source,environment,commit_sha,duration_ms,observed_at
              FROM project_health_results
              ORDER BY check_id,observed_at DESC,id DESC""").fetchall()
            records = conn.execute("""SELECT check_id,status,detail,source,environment,
              commit_sha,duration_ms,observed_at FROM project_health_results
              ORDER BY observed_at DESC,id DESC LIMIT 100""").fetchall()
        store = "postgresql"
    except Exception as error:
        # The dashboard falls back to the in-memory results and says so in "store".
        from core.infra.logging import report_swallowed_error
        report_swallowed_error("health_results_read", error, component="health_monitor")

    def public(row):
        return {"id":row["check_id"],"status":row["status"],"detail":row["detail"],
                "source":row["source"],"environment":row["environment"],
                "commit":row["commit_sha"] or None,
                "durationMs":row["duration_ms"],"at":row["observed_at"].isoformat()}

    latest = {row["check_id"]:public(row) for row in latest_rows if row["check_id"] in CATALOG}
    history = [public(row) for row in records if row["check_id"] in CATALOG]
    # A missing dedicated test account is not a regression of an operation
    # already confirmed during normal use. Preserve its ORIGINAL timestamp.
    pending = [key for key, row in latest.items() if row["status"] in {"unknown", "skipped"}
               and not row["detail"].startswith("Uso reale:")]
    if pending:
        try:
            with db_connection(ensure_schema=False) as conn:
                previous = conn.execute("""SELECT DISTINCT ON (check_id)
                  check_id,status,detail,source,environment,commit_sha,duration_ms,observed_at
                  FROM project_health_results WHERE check_id=ANY(%s)
                    AND (status IN ('pass','fail') OR detail LIKE 'Uso reale:%%')
                  ORDER BY check_id,observed_at DESC,id DESC""", (pending,)).fetchall()
            for row in previous:
                age = (datetime.now(UTC) - row["observed_at"]).total_seconds()
                if (row["status"] in {"pass", "fail"} and row["detail"].startswith("Uso reale:") and row["commit_sha"] == _release()
                    and row["environment"] == _environment()
                    and 0 <= age <= CATALOG[row["check_id"]].get("maxAgeSeconds", 86400)):
                    latest[row["check_id"]] = public(row)
        except Exception:
            pass
    volatile = snapshot()
    # Temporary snapshot is expressly labeled as such, not durable evidence.
    if not latest and volatile["checks"]:
        for check in volatile["checks"]:
            latest[check["id"]] = {
                "id":check["id"],"status":check["status"],
                "detail":check["detail"],"source":"periodic",
                "environment":check.get("environment", "api-process-volatile"),
                "commit":check.get("commit") or None,
                "durationMs":check.get("durationMs",0),
                "at":check["checkedAt"],
            }
    return {"catalog":list(CATALOG.values()),"components":CATALOG_COMPONENTS(),
            "latest":latest,"history":history[:100],"historyStore":store,
            "updatedAt":_now(), "runtimeCommit":_release() or None}


def CATALOG_COMPONENTS():
    from core.health_catalog import COMPONENTS
    return COMPONENTS


@router.get("/project/checks")
def current_checks():
    return snapshot()


@router.get("/system/health-transitions")
def health_transitions():
    """OK -> error -> restored history for the collaudi panel."""
    from fastapi import HTTPException

    from core.domain.health_alerts import timeline
    try:
        return timeline()
    except Exception:
        raise HTTPException(503, "Cronologia dei controlli non disponibile: verifica il database.") from None


@router.get("/system/health-dashboard")
def dashboard_endpoint():
    return health_dashboard()
