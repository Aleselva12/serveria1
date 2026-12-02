"""Validate the remaining Atlas protocols and exercise PostgreSQL with fixtures."""
import json
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.parse import urlparse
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

    def test_recorded_evidence_has_scope_identity_and_explicit_outcome(self):
        tree = Path(__file__).resolve().parents[1] / 'frontend' / 'src' / 'tree'
        plan = json.loads((tree / 'atlas-acceptance.json').read_text(encoding='utf-8'))
        evidence = json.loads((tree / 'atlas-acceptance-evidence.json').read_text(encoding='utf-8'))
        node_ids = {node for case in plan['cases'] for node in case['nodes']}
        self.assertEqual(evidence['version'], 1)
        self.assertTrue(evidence['reports'])
        for report in evidence['reports']:
            with self.subTest(kind=report['kind'], at=report['at']):
                self.assertIn(report['result'], ('pass', 'fail', 'inconclusive'))
                self.assertTrue(report['scope'].strip())
                self.assertTrue(report['environment'].strip())
                self.assertIsNotNone(datetime.fromisoformat(report['at']).utcoffset())
                self.assertRegex(report['revision'], r'^(?:[0-9a-f]{40}|sha256:[0-9a-f]{64})$')
                self.assertTrue(report['nodes'])
                self.assertLessEqual(set(report['nodes']), node_ids)
                self.assertLessEqual(set(report['completed']), set(report['nodes']))
                if report['result'] != 'pass':
                    self.assertFalse(report['completed'])
                if 'link' in report and not report['link'].startswith('#'):
                    self.assertEqual(urlparse(report['link']).scheme, 'https')


class AtlasAcceptanceQuoteTests(unittest.TestCase):
    def test_explicit_prices_produce_distinct_and_consistent_pdf_revisions(self):
        from pypdf import PdfReader

        from email_agent import email_tools

        generate = email_tools.generate_quote_pdf.func.__wrapped__
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(email_tools, 'QUOTE_ROOT', Path(folder)), \
                patch.object(email_tools, '_require_permission'):
            expected = [(10, 30, 6.6, 36.6), (12.5, 35, 7.7, 42.7)]
            for revision, (price, subtotal, vat, total) in enumerate(expected, start=1):
                items = [
                    {'description': 'Articolo di collaudo', 'quantity': 2, 'unit_price': price},
                    {'description': 'Accessori di collaudo', 'quantity': 1, 'unit_price': 10},
                ]
                result = json.loads(generate(customer_name='Cliente di collaudo', items_json=json.dumps(items),
                                             quote_number=f'ATLAS-{revision}', filename=f'revisione-{revision}.pdf'))
                self.assertEqual((result['status'], result['subtotal'], result['vat'], result['total']),
                                 ('ok', subtotal, vat, total))
                self.assertEqual(result['items'][0]['unit_price'], price)
                pdf = PdfReader(result['pdf_path'])
                self.assertTrue(any(f'ATLAS-{revision}' in page.extract_text() for page in pdf.pages))
            self.assertEqual(len(list(Path(folder).glob('*.pdf'))), 2)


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

    def test_failed_delegation_records_the_child_and_resource_decision(self):
        from core.infra.event_bus import bus
        from core.runtime import Runtime
        from tools import search_agent_tool

        runtime = Runtime()
        self.addCleanup(runtime.shutdown)
        unavailable = SimpleNamespace(stream=Mock(side_effect=ConnectionError('fixture unavailable')))
        with patch('search_agent.search_graph.graph', unavailable):
            run = runtime.submit('atlas-delegation-' + uuid4().hex,
                                 lambda _: search_agent_tool.invoke({'query': 'Documento di collaudo'}))
            self.assertTrue(run.done.wait(5))
        self.assertEqual(run.status, 'failed')
        unavailable.stream.assert_called_once()
        with db_connection() as connection:
            child, = connection.execute('SELECT id,target,status,error_type FROM runtime_runs WHERE parent_run_id=%s',
                                        (run.id,)).fetchall()
        self.assertEqual((child['target'], child['status'], child['error_type']),
                         ('local_research_agent', 'failed', 'ConnectionError'))
        events, _ = bus.read(run_id=run.id)
        decisions = [event for event in events if event['type'] == 'component.finished'
                     and event['component_run_id'] == str(child['id'])]
        self.assertEqual([event['payload']['decision'] for event in decisions], ['resource_unavailable'])

    def add_memory(self, memory_type, content, embedding, model):
        row = save_memory(memory_type=memory_type, key='atlas-' + uuid4().hex, content=content)
        self.addCleanup(delete_memory, str(row['id']))
        with db_connection() as connection:
            connection.execute('UPDATE memories SET embedding=%s,embedding_model=%s,embedding_dimensions=%s WHERE id=%s',
                               (Vector(embedding), model, len(embedding), row['id']))
        return row['id']
