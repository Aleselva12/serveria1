"""Validate the remaining Atlas protocols and exercise PostgreSQL with fixtures."""
import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from pgvector import Vector

from core.domain.memory import delete_memory, save_memory, search_memories
from core.infra.database import MIGRATIONS_ROOT, db_connection


class AtlasAcceptanceCatalogTests(unittest.TestCase):
    def test_every_remaining_protocol_points_to_unique_current_nodes(self):
        tree = Path(__file__).resolve().parents[1] / 'frontend' / 'src' / 'tree'
        schema = json.loads((tree / 'cora-plan.snapshot.json').read_text(encoding='utf-8'))
        plan = json.loads((tree / 'atlas-acceptance.json').read_text(encoding='utf-8'))
        statuses = {node['id']: node.get('status') for node in schema['nodes']}
        ids = set()
        counts = dict.fromkeys(('host', 'integration', 'browser', 'release'), 0)
        self.assertEqual(plan['version'], 1)
        for case in plan['cases']:
            self.assertIn(case['id'], case['nodes'])
            self.assertTrue(case['title'].strip())
            self.assertTrue(case['environment'].strip())
            self.assertTrue(case['criterion'].strip())
            for node_id in case['nodes']:
                self.assertNotIn(node_id, ids)
                self.assertIn(statuses.get(node_id), ('present', 'partial'))
                ids.add(node_id)
                counts[case['method']] += 1
        self.assertEqual(counts, {'host': 20, 'integration': 40, 'browser': 13, 'release': 10})


@unittest.skipUnless(os.getenv('CORA_RUNTIME_TEST_DATABASE_URL'), 'Requires disposable PostgreSQL+pgvector')
class AtlasAcceptancePostgresTests(unittest.TestCase):
    def test_installed_schema_records_all_migrations_and_vector_extension(self):
        expected = ['0001_baseline', *(path.stem for path in sorted(MIGRATIONS_ROOT.glob('[0-9][0-9][0-9][0-9]_*.sql')))]
        with db_connection() as connection:
            applied = connection.execute('SELECT version FROM cora_schema_migrations ORDER BY version').fetchall()
            extension = connection.execute("SELECT 1 FROM pg_extension WHERE extname='vector'").fetchone()
        self.assertEqual([row['version'] for row in applied], expected)
        self.assertIsNotNone(extension)

    def test_hybrid_retrieval_ranks_matching_vectors_and_respects_type_and_model(self):
        query = 'recupero-' + uuid4().hex
        model = 'modello-' + uuid4().hex
        with patch.dict(os.environ, {'CORA_MEMORY_MIN_SCORE': '0.25'}), \
                patch('core.domain.memory.embed_text', return_value=([1.0, 0.0], model)):
            lexical = self.add_memory('note', f'Corrispondenza esatta {query}', [1.0, 0.0], model)
            similar = self.add_memory('note', 'Rilevante solo per vettore', [0.8, 0.6], model)
            wrong_type = self.add_memory('person', 'Altro tipo, stesso vettore', [1.0, 0.0], model)
            self.add_memory('note', 'Modello incompatibile', [1.0, 0.0], 'altro-modello')
            self.add_memory('note', 'Vettore non pertinente', [0.0, 1.0], model)

            ranked = search_memories(query, memory_type='note')
            self.assertEqual([row['id'] for row in ranked], [lexical, similar])
            self.assertGreater(ranked[0]['search_score'], ranked[1]['search_score'])
            self.assertTrue(all('embedding' not in row for row in ranked))
            self.assertIn(wrong_type, {row['id'] for row in search_memories(query)})

    def add_memory(self, memory_type, content, embedding, model):
        row = save_memory(memory_type=memory_type, key='atlas-' + uuid4().hex, content=content)
        self.addCleanup(delete_memory, str(row['id']))
        with db_connection() as connection:
            connection.execute('UPDATE memories SET embedding=%s,embedding_model=%s,embedding_dimensions=%s WHERE id=%s',
                               (Vector(embedding), model, len(embedding), row['id']))
        return row['id']
