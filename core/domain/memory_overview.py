"""Read-only inventory of the records shown in the memory nucleus."""

from core.infra.database import db_connection

POINTS_PER_ARCHIVE = 200

# These queries have a common projection. Counts are evaluated before LIMIT.
ARCHIVES = {
    "episodic": """
        SELECT id::text, title, left(summary, 1200) AS detail, created_at AS at,
               episode_type AS kind, metadata->>'run_id' AS source,
               count(*) OVER () AS total
        FROM episodes ORDER BY created_at DESC, id LIMIT %s
    """,
    "symbolic": """
        SELECT c.id::text, v.document->>'title' AS title,
               left(v.document->>'description', 1200) AS detail, v.created_at AS at,
               v.document->>'kind' AS kind, v.document->>'state' AS state,
               c.scope, v.document->'source_runs'->>0 AS source,
               coalesce(v.document->'relations', '[]') AS relations,
               count(*) OVER () AS total
        FROM memory_cards c JOIN memory_card_versions v
          ON v.card_id=c.id AND v.version=c.current_version
        WHERE v.document->>'state' IN ('draft', 'approved')
        ORDER BY v.created_at DESC, c.id LIMIT %s
    """,
    "semantic": """
        SELECT id::text, key AS title, left(content, 1200) AS detail,
               updated_at AS at, memory_type AS kind, source,
               count(*) OVER () AS total
        FROM memories WHERE expires_at IS NULL OR expires_at > now()
        ORDER BY updated_at DESC, id LIMIT %s
    """,
    "working": """
        SELECT jsonb_build_array(agent_id, thread_id)::text AS id, agent_id AS title,
               'Conversazione: ' || thread_id AS detail, updated_at AS at,
               count(*) OVER () AS total
        FROM working_memory WHERE expires_at IS NULL OR expires_at > now()
        ORDER BY updated_at DESC, agent_id, thread_id LIMIT %s
    """,
    "context": """
        SELECT id::text, 'Contesto permanente' AS title, left(content, 1200) AS detail,
               updated_at AS at, count(*) OVER () AS total
        FROM system_context WHERE id=1 AND nullif(btrim(content),'') IS NOT NULL
        LIMIT %s
    """,
}


def memory_overview():
    with db_connection() as conn:
        archives = {}
        for kind, query in ARCHIVES.items():
            items = [dict(row) for row in conn.execute(query, (POINTS_PER_ARCHIVE,))]
            total = items[0]["total"] if items else 0
            for item in items:
                item.pop("total")
            archives[kind] = {"total": total, "items": items}
    return archives
