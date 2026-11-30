"""A cancelled automation rejects its pending request, as the owner's "Rifiuta" would."""
import os
import unittest
from uuid import uuid4

from core.domain import automation_runs as runs
from core.infra.database import db_connection


@unittest.skipUnless(os.getenv('CORA_RUNTIME_TEST_DATABASE_URL'), 'Requires disposable PostgreSQL')
class WithdrawApprovalPostgresTests(unittest.TestCase):
    def tearDown(self):
        from core.infra.database import close_pool
        close_pool()

    def test_action_request_is_rejected_once_and_leaves_attivita(self):
        identifier = uuid4()
        with db_connection() as c:
            c.execute("""INSERT INTO action_approvals (id,actor,action,tool_id,payload)
                         VALUES (%s,'automation','send','email.send','{}'::jsonb)""", (identifier,))
        runs.withdraw_approval(str(identifier))
        with db_connection() as c:
            row = c.execute('SELECT status,resolved_by FROM action_approvals WHERE id=%s', (identifier,)).fetchone()
        self.assertEqual((row['status'], row['resolved_by']), ('rejected', 'automazione annullata'))
        from core.governance import list_approvals
        self.assertNotIn(identifier, [item['id'] for item in list_approvals()])
        with self.assertRaises(ValueError):
            runs.withdraw_approval(str(identifier))

    def test_calendar_proposal_is_rejected(self):
        identifier = uuid4()
        with db_connection() as c:
            c.execute("""INSERT INTO calendar_proposals (id,actor,action,payload)
                         VALUES (%s,'automation','create','{"title":"Prova"}'::jsonb)""", (identifier,))
        runs.withdraw_approval('calendar:' + str(identifier))
        with db_connection() as c:
            row = c.execute('SELECT status FROM calendar_proposals WHERE id=%s', (identifier,)).fetchone()
        self.assertEqual(row['status'], 'rejected')


if __name__ == '__main__':
    unittest.main()
