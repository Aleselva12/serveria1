import io
import os
import tempfile
import unittest
from unittest.mock import patch

from core.domain import memory_transfer as mt
from core.domain.system_context import get_system_context, update_system_context


@unittest.skipUnless(os.getenv("CORA_RUNTIME_TEST_DATABASE_URL") and os.getenv("CORA_RUNTIME_TEST_DATABASE_URL")==os.getenv("CORA_DATABASE_URL"),"isolated")
class Transfer(unittest.TestCase):
    def test_roundtrip(self):
        # Restore requires an empty database, even after other integration tests.
        from uuid import uuid4

        import psycopg
        from psycopg import sql
        from psycopg.conninfo import make_conninfo

        from core.infra import database as db

        url = os.environ["CORA_RUNTIME_TEST_DATABASE_URL"]
        admin = self.enterContext(psycopg.connect(url, autocommit=True))
        name = "transfer_test_" + uuid4().hex
        ident = sql.Identifier(name)
        admin.execute(sql.SQL("CREATE DATABASE {}").format(ident))
        self.addCleanup(admin.execute, sql.SQL("DROP DATABASE {}").format(ident))
        db.close_pool()
        self.enterContext(patch.object(db,"DATABASE_URL",make_conninfo(url,dbname=name)))
        self.enterContext(patch.object(db,"_schema_ready",False))
        self.addCleanup(db.close_pool)
        tmp=self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ,CORA_CHAT_ATTACHMENTS_ROOT=tmp))
        out=io.BytesIO()
        report=mt.export(out)
        raw=out.getvalue()
        with self.assertRaises(ValueError):mt.restore(io.BytesIO(raw[:-30]))
        self.assertEqual(mt.restore(io.BytesIO(raw)),report)
        update_system_context('Intatto')
        with self.assertRaises(ValueError):mt.restore(io.BytesIO(raw))
        self.assertEqual(get_system_context()['content'],'Intatto')

    def test_path(self):
        from pathlib import Path
        with self.assertRaises(ValueError):mt.attachment(Path('/tmp'),dict(id='00000000-0000-0000-0000-000000000001',storage_path='../abc'))
