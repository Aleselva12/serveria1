"""On-demand metadata about Cora's memory branches and supporting storage."""

from os import walk
from pathlib import Path
from shutil import disk_usage

from core.infra.database import db_connection
from core.infra.file_paths import configured_path, knowledge_root

BRANCHES = {
    "episodic": ("PostgreSQL · episodes", "Resoconti consultabili dei turni di chat. Il prompt usa la cronologia e le sue sintesi."),
    "symbolic": ("PostgreSQL · biblioteca", "Schede revisionabili con fonti e relazioni. La biblioteca si consulta su richiesta."),
    "semantic": ("PostgreSQL + pgvector · memories", "Memorie persistenti ricercabili per testo e vettore con gli strumenti di Cora."),
    "working": ("PostgreSQL · working_memory", "Stato temporaneo di agenti e conversazioni, con scadenza."),
    "context": ("PostgreSQL · system_context", "Profilo scritto dal proprietario. Entra in ogni richiesta, per tutti gli agenti."),
    "chat": ("PostgreSQL e trascrizioni Markdown", "I turni recenti e le sintesi alimentano il prompt entro il budget. Le trascrizioni sono copie derivate."),
    "vectors": ("PostgreSQL + pgvector · Ollama", "L’indicizzatore calcola vettori dei messaggi. Il recupero dei turni indicizzati nel prompt rimane da integrare."),
    "evidence": ("PostgreSQL · registri di esecuzione", "Esecuzioni, eventi e diagnostica consultabili. Costituiscono una parte del registro delle evidenze."),
    "documents": ("Libreria IA e archivio degli originali", "Fonti documentali consultabili dagli strumenti della Libreria. Le copie di lavoro e gli originali hanno ruoli distinti."),
    "applications": ("Database separati da Cora", "Fonti applicative. Gli appunti Clienti e le anagrafiche AdHoc seguono le regole dei rispettivi gestionali."),
    "storage": ("Filesystem e volumi del server", "Supporto fisico dei registri. La destinazione definitiva dei dati e dei backup è prevista sul NAS."),
}

# Dictionary values are fixed SQL, with one result column per metric.
METRICS = {
    "episodic": """
        SELECT count(*) AS "Episodi",
               count(*) FILTER (WHERE EXISTS (
                   SELECT 1 FROM runtime_runs r WHERE r.id::text = episodes.metadata->>'run_id'
               )) AS "Con esecuzione registrata" FROM episodes
    """,
    "symbolic": """
        SELECT count(*) FILTER (WHERE document->>'state'='draft') AS "Bozze",
               count(*) FILTER (WHERE document->>'state'='approved') AS "Approvate",
               count(*) FILTER (WHERE document->>'state'='archived') AS "Archiviate",
               coalesce(sum(jsonb_array_length(coalesce(document->'relations','[]'))), 0)::bigint AS "Relazioni correnti"
        FROM memory_cards c JOIN memory_card_versions v ON c.id=v.card_id AND c.current_version=v.version
    """,
    "semantic": """
        SELECT count(*) FILTER (WHERE expires_at IS NULL OR expires_at>now()) AS "Voci attive",
               count(*) FILTER (WHERE expires_at<=now()) AS "Voci scadute",
               (SELECT count(*) FROM memory_sources) AS "Riferimenti alle fonti" FROM memories
    """,
    "working": """
        SELECT count(*) FILTER (WHERE expires_at IS NULL OR expires_at>now()) AS "Stati attivi",
               count(*) FILTER (WHERE expires_at<=now()) AS "Stati scaduti" FROM working_memory
    """,
    "context": """
        SELECT count(*) FILTER (WHERE nullif(btrim(content),'') IS NOT NULL) AS "Contesto compilato",
               (SELECT count(*) FROM system_context_versions) AS "Versioni registrate" FROM system_context
    """,
    "chat": """
        SELECT (SELECT count(*) FROM conversations) AS "Conversazioni",
               (SELECT count(*) FROM messages) AS "Messaggi",
               (SELECT count(*) FROM conversation_summaries) AS "Sintesi",
               (SELECT count(*) FROM context_jobs) AS "Sintesi in coda"
    """,
    "vectors": """
        SELECT count(embedding) AS "Messaggi indicizzati",
               count(*) FILTER (WHERE embedding IS NULL) AS "Messaggi senza vettore",
               count(*) FILTER (WHERE embedding IS NULL AND (metadata->>'embedding_attempts')::int >= 5)
                   AS "Tentativi esauriti"
        FROM messages
    """,
    "evidence": """
        SELECT (SELECT count(*) FROM runtime_runs) AS "Esecuzioni",
               (SELECT count(*) FROM domain_events) AS "Eventi di dominio",
               (SELECT count(*) FROM diagnostic_events) AS "Eventi diagnostici"
    """,
}


def count_files(path, suffix=None):
    if not path.is_dir():
        return None

    def inaccessible(error):
        raise error

    total = 0
    try:
        for directory, subdirs, names in walk(path, onerror=inaccessible, followlinks=False):
            subdirs[:] = [name for name in subdirs if not name.startswith(".")]
            total += sum(
                1 for name in names
                if not name.startswith(".") and (suffix is None or name.lower().endswith(suffix))
                and not (Path(directory) / name).is_symlink()
            )
    except OSError:
        return None
    return total


def storage_metrics():
    host = Path("/host")
    drive = Path("/nas/drive")
    local = host if host.is_mount() else Path("/state")
    stats = disk_usage(local)
    try:
        same_device = local.stat().st_dev == drive.stat().st_dev
        shared = "Sul filesystem locale" if same_device else "Su un altro filesystem"
    except OSError:
        shared = "Percorso non disponibile"
    return {
        "Spazio totale": f"{stats.total / 1024**3:.0f} GiB",
        "Spazio disponibile": f"{stats.free / 1024**3:.0f} GiB",
        "Area dati condivisa": shared,
        "Stato Cora": "/state",
    }


def branch_inventory(branch):
    location, use = BRANCHES[branch]
    if branch in METRICS:
        with db_connection() as conn:
            metrics = dict(conn.execute(METRICS[branch]).fetchone())
        if branch == "chat":
            root = configured_path("CORA_CHAT_TRANSCRIPT_ROOT", "./data/chat-transcripts")
            metrics["Trascrizioni Markdown"] = count_files(root, ".md")
    elif branch == "documents":
        originals = configured_path("CORA_LIBRARY_ORIGINALS_ROOT", "./data/library_originals")
        metrics = {
            "File nella Libreria IA": count_files(knowledge_root()),
            "File negli originali": count_files(originals),
        }
    elif branch == "storage":
        metrics = storage_metrics()
    else:
        metrics = {
            "Clienti": "PostgreSQL · appunti e recapiti",
            "AdHoc": "SQL Server · anagrafiche e documenti",
            "Magazzino Tele": "MySQL · dati gestionali",
            "Immich": "PostgreSQL e filesystem · foto e metadati",
        }
    return {"location": location, "use": use, "metrics": metrics}
