"""Health history keeps one week, plus each check's latest result and latest pass/fail."""
import os
import unittest
from unittest.mock import patch

from core.infra.database import db_connection
from core.verify import project_checks as checks


@unittest.skipUnless(os.getenv('CORA_RUNTIME_TEST_DATABASE_URL'), 'Requires disposable PostgreSQL')
class HealthRetentionPostgresTests(unittest.TestCase):
    def setUp(self):
        with db_connection() as c:
            c.execute('TRUNCATE project_health_results')

    def tearDown(self):
        from core.infra.database import close_pool
        close_pool()

    def add(self, check, status, days_ago, detail='ok'):
        with db_connection() as c:
            return c.execute("""INSERT INTO project_health_results
                (check_id,status,detail,source,environment,commit_sha,duration_ms,observed_at)
                VALUES (%s,%s,%s,'periodic','debian-api','abc',1,NOW()-make_interval(days => %s))
                RETURNING id""", (check, status, detail, days_ago)).fetchone()['id']

    def remaining(self):
        with db_connection() as c:
            return {row['id'] for row in c.execute('SELECT id FROM project_health_results')}

    def test_old_rows_go_but_latest_and_latest_verdict_of_each_check_stay(self):
        old_periodic = [self.add('database', 'pass', d) for d in (30, 20, 10)]
        recent = [self.add('database', 'pass', d) for d in (3, 1)]
        # A release-scoped check last run two weeks ago: its only verdict must survive.
        verdict = self.add('gmail_e2e', 'pass', 20)
        latest_unknown = self.add('gmail_e2e', 'unknown', 14)
        older_verdict = self.add('gmail_e2e', 'fail', 25)
        real_use = self.add('calendar_e2e', 'skipped', 12, detail='Uso reale: evento creato')
        with db_connection() as c:
            removed = checks.prune_health_results(c, batch=2)
        kept = self.remaining()
        self.assertEqual(removed, len(old_periodic) + 1)
        self.assertTrue(set(recent) <= kept)
        self.assertTrue({verdict, latest_unknown, real_use} <= kept)
        self.assertFalse(set(old_periodic) & kept)
        self.assertNotIn(older_verdict, kept)

    def test_prune_runs_at_most_every_six_hours(self):
        calls = []
        with patch.object(checks, 'prune_health_results', side_effect=lambda db: calls.append(db) or 0), \
                patch.object(checks, '_last_prune', None):
            checks._maybe_prune('db')
            checks._maybe_prune('db')
        self.assertEqual(len(calls), 1)

    def test_prune_failure_never_stops_the_monitor(self):
        with patch.object(checks, 'prune_health_results', side_effect=RuntimeError('locked')), \
                patch.object(checks, '_last_prune', None), \
                patch('core.infra.logging.report_swallowed_error') as report:
            checks._maybe_prune('db')
        report.assert_called_once()


if __name__ == '__main__':
    unittest.main()
