import json
import os
import unittest
from datetime import UTC, datetime
from unittest.mock import patch
from uuid import uuid4

from core.infra.database import close_pool, db_connection
from core.verify import node_verification as n


@unittest.skipUnless(os.getenv('OP06_ISOLATED')=='1','solo postgres isolato')
class TestScheduler(unittest.TestCase):
 def setUp(self):
  with db_connection() as c:
   self.assertEqual(c.execute("select current_database() as db").fetchone()['db'],'op06_tmp')
  self.db=n._connection()
  self.addCleanup(self.db.close)
  self.db.execute("CREATE TEMP TABLE node_verification_runs(id uuid PRIMARY KEY,snapshot jsonb,created_at timestamptz DEFAULT clock_timestamp())")
  self.sha="a"*40
  self.target=str(uuid4())
  for m in (patch.object(n,"_connection",return_value=self.db),patch.object(self.db,'close'),patch.object(n,'_installed_release',return_value=self.sha),patch('core.verify.project_checks._environment',return_value='debian-api'),patch.object(n,'_launch')):
   m.start();self.addCleanup(m.stop)
  self.addCleanup(close_pool)
 def add(self,**kw):
  self.db.execute("insert into node_verification_runs(id,snapshot) values(%s,%s)",(uuid4(),json.dumps(kw)))
 def test_offline_then_online_and_reset(self):
  self.add(targets=dict(desktopMachineId=self.target))
  self.add(trigger="nightly",targets={})
  with patch.object(n.verify_nodes,'available_checks',return_value=['desktop_e2e','database']),patch('core.api.machines_api._find',return_value={'fqdn':'desktop'}),patch('core.api.machines_api._probe',side_effect=[(False,),(True,)]):
   for day,online in [(2,False),(3,True)]:
    self.assertEqual(n.nightly_verify(datetime(2040,1,day,3,15,tzinfo=UTC)),'started')
    body,trigger,checks=n._launch.call_args.args
    self.assertEqual(bool(body.desktopMachineId),online)
    self.assertEqual('desktop_e2e' in checks,online)
    self.add(trigger=trigger,targets=body.model_dump(mode='json'))
  self.add(trigger='manual',targets={})
  self.add(trigger='auto',targets={'desktopMachineId':self.target})
  self.assertEqual(n.auto_verify_release(),'started')
  self.assertIsNone(n._launch.call_args.args[0].desktopMachineId)
 def test_release(self):
  for status in ('interrupted','failed','running','completed'):
   self.add(release=self.sha,status=status,trigger='auto')
   self.assertEqual(n.auto_verify_release(),'already_verified' if status=='completed' else 'started')
 def test_sources(self):
  for trigger in ('nightly','auto','manual'):
   job=dict(id=str(uuid4()),results=[],checks=['database'],total=1,trigger=trigger)
   self.db.execute("insert into node_verification_runs(id,snapshot) values(%s,%s)",(job['id'],json.dumps(job)))
   def run(settings,on_result):
    on_result(dict(id='database',status='pass',detail='ok',environment='isolated',commit=self.sha,durationMs=1,at=n._now()))
   with patch.object(n.verify_nodes,'execute',side_effect=run),patch('core.domain.health_alerts.observe'),patch('core.host_maintenance.ensure',return_value={}):
    n._run(self.db,job,{})
   self.assertEqual(job['status'],'completed')
   self.assertEqual(self.db.execute("select source from project_health_results order by id desc limit 1").fetchone()['source'],trigger)
