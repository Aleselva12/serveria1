"""A failed embedding is retried later, a bounded number of times, never marked as done."""
import os
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from core.domain import background_embeddings as worker
from core.infra.database import db_connection


@unittest.skipUnless(os.getenv('CORA_RUNTIME_TEST_DATABASE_URL'), 'Requires disposable PostgreSQL+pgvector')
class EmbeddingRetryPostgresTests(unittest.TestCase):
    def setUp(self):
        with db_connection() as c:
            c.execute('TRUNCATE memories,context_jobs,conversations CASCADE')
            self.conversation = uuid4()
            c.execute('INSERT INTO conversations(id) VALUES(%s)', (self.conversation,))

    def tearDown(self):
        from core.infra.database import close_pool
        close_pool()

    def message(self, content='ciao', **columns):
        identifier = uuid4()
        with db_connection() as c:
            c.execute('INSERT INTO messages(id,conversation_id,role,content) VALUES(%s,%s,%s,%s)',
                      (identifier, self.conversation, 'user', content))
            for name, value in columns.items():
                c.execute(f'UPDATE messages SET {name}=%s WHERE id=%s', (value, identifier))
        return identifier

    def row(self, identifier):
        with db_connection() as c:
            return c.execute('SELECT embedding,embedding_model,metadata FROM messages WHERE id=%s', (identifier,)).fetchone()

    def run_once(self, vectors):
        runtime = SimpleNamespace(lock=threading.Lock(), slot=threading.Lock(), closed=False,
                                  last_foreground=float('-inf'), snapshot=lambda: [])
        with patch.object(worker, 'runtime', runtime), patch.object(worker, '_stop', threading.Event()), \
                patch.object(worker, 'EMBEDDING_MODEL', 'test-model'), \
                patch.object(worker, 'embed_batch', side_effect=lambda texts: vectors[:len(texts)]) as embed:
            worked = worker.index_pending_once()
        return worked, embed

    def make_due(self, identifier):
        with db_connection() as c:
            c.execute("""UPDATE messages SET metadata=jsonb_set(metadata,'{embedding_retry_at}',to_jsonb(NOW()-INTERVAL '1 second'))
                         WHERE id=%s""", (identifier,))

    def test_failure_is_retried_after_a_wait_and_success_clears_the_counter(self):
        identifier = self.message()
        self.run_once([None])
        row = self.row(identifier)
        self.assertIsNone(row['embedding'])
        self.assertIsNone(row['embedding_model'])
        self.assertEqual(row['metadata']['embedding_attempts'], 1)
        # Not retried before its wait expires.
        worked, embed = self.run_once([[0.5, 0.5]])
        self.assertFalse(worked)
        embed.assert_not_called()
        self.make_due(identifier)
        self.run_once([[0.5, 0.5]])
        row = self.row(identifier)
        self.assertIsNotNone(row['embedding'])
        self.assertEqual(row['embedding_model'], 'test-model')
        self.assertNotIn('embedding_attempts', row['metadata'] or {})
        self.assertNotIn('embedding_retry_at', row['metadata'] or {})

    def test_retries_stop_after_the_maximum(self):
        identifier = self.message()
        for _ in range(worker.MAX_EMBEDDING_ATTEMPTS):
            self.make_due(identifier) if self.row(identifier)['metadata'] else None
            self.run_once([None])
        self.make_due(identifier)
        worked, embed = self.run_once([[1.0]])
        self.assertFalse(worked)
        embed.assert_not_called()
        self.assertEqual(self.row(identifier)['metadata']['embedding_attempts'], worker.MAX_EMBEDDING_ATTEMPTS)

    def test_rows_marked_by_the_old_worker_are_picked_up_again(self):
        # Old behaviour: a failure wrote the model name with no vector, excluding the row for good.
        identifier = self.message(embedding_model='nomic-embed-text')
        self.run_once([[0.1, 0.2]])
        row = self.row(identifier)
        self.assertIsNotNone(row['embedding'])
        self.assertEqual(row['embedding_model'], 'test-model')

    def test_failed_memory_is_retried_and_keeps_its_version(self):
        from core.domain.memory import save_memory
        with patch('core.domain.memory.embed_text', return_value=(None, None)):
            memory = save_memory(memory_type='note', key='retry', content='Da indicizzare')
        self.run_once([None])
        with db_connection() as c:
            row = c.execute('SELECT version,embedding,embedding_model,metadata FROM memories WHERE id=%s', (memory['id'],)).fetchone()
        self.assertEqual(row['version'], memory['version'])
        self.assertIsNone(row['embedding_model'])
        self.assertEqual(row['metadata']['embedding_attempts'], 1)

    def test_retry_delays_grow_and_stop_at_the_last_one(self):
        self.assertEqual([worker._retry_delay(n) for n in range(6)], [60, 600, 3600, 21600, 21600, 21600])


if __name__ == '__main__':
    unittest.main()
