import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from core import model_garage as g


class Garage(unittest.TestCase):
 def setUp(self):
  tmp=tempfile.TemporaryDirectory()
  self.addCleanup(tmp.cleanup)
  for m in [patch.object(g,'STATE',Path(tmp.name)/'state.json'),patch.object(g,'SOCKET','fake'),patch.object(g,'protected',lambda s:g.PERMANENT|set(s['pinned']))]:
   m.start();self.addCleanup(m.stop)
  self.disk=dict(online=True,free=200*g.G,models=[dict(model='demo:1b',size=g.G)])
 def test_permanent(self):
  for n in g.PERMANENT:
   with self.assertRaises(ValueError):g.enqueue('return',n,confirm=True)
 def test_manual(self):
  with self.assertRaises(ValueError):g.enqueue('return','demo:1b')
  with self.assertRaises(ValueError):g.enqueue('archive','../x')
 def test_duplicate_cancel(self):
  g.enqueue('restore','demo:1b')
  with self.assertRaises(ValueError):g.enqueue('test','demo:1b')
  g.enqueue('cancel',g.state()['queue'][0]['id'])
  self.assertFalse(g.state()['queue'])
 def test_space(self):
  with self.assertRaises(ValueError):g.room(self.disk,51*g.G,{},g.state())
  with self.assertRaises(ValueError):g.room(self.disk,5*g.G,{'x':{'size':147*g.G}},g.state())
  with self.assertRaises(ValueError):g.room(dict(self.disk,online=False),1,{},g.state())
 def test_priority(self):
  with patch.object(g,'rpc',return_value={'digest':'abc'}) as call:
   self.assertEqual('NAS',g.ensure('demo:1b',self.disk,{},g.state(),allow_web=True,size=g.G))
   call.assert_called_once_with('restore','demo:1b')
   self.assertEqual('SSD',g.ensure('demo:1b',self.disk,{'demo:1b':{}},g.state()))
 def test_window(self):
  for h,m,v in [(4,44,False),(4,45,True),(6,29,True),(6,30,False)]:
   self.assertEqual(g.night_window(datetime(2026,1,1,h,m)),v)
 def test_automatic_cap(self):
  with patch.object(g,'idle',return_value=True),patch.object(g,'night_window',return_value=True),patch.object(g,'models',return_value={}),patch.object(g,'rpc',return_value=self.disk),patch.object(g,'ollama',return_value={'models':[]}),patch.object(g,'candidate',return_value=('demo:1b',g.G)),patch.object(g,'process',return_value='OK') as f:
   g.tick();g.tick()
   self.assertEqual(f.call_count,1)
   self.assertEqual(g.state()['history'][0]['detail'],'OK')
 def test_success_only(self):
  t={'status':'completed','results':{k:{'status':'pass'} for k in ('italiano','istruzioni','json','strumenti')}}
  self.assertTrue(g.verdict(t));t['results'].pop('json');self.assertFalse(g.verdict(t))
 def test_loan_must_be_confirmed_and_matching(self):
  with self.assertRaises(ValueError):g.enqueue('borrow','demo:1b')
  s=g.state();s['loans']={'demo:1b':dict(until=0,digest='abc')}
  self.assertIsNone(g.expired(s,{'demo:1b':dict(digest='different')}))
  g.save(s);g.enqueue('pin','demo:1b')
  self.assertFalse(g.state()['loans'])
 def test_disabled_night(self):
  g.enqueue('night',confirm=False)
  with self.assertRaises(ValueError):g.enqueue('tonight','demo:1b',g.G)
  with patch.object(g,'candidate') as scan:
   g.tick();scan.assert_not_called()
 def test_changed_during_copy(self):
  g.enqueue('return','demo:1b',confirm=True)
  with patch.object(g,'models',return_value={'demo:1b':{'digest':'b'}}),patch.object(g,'idle',return_value=True),patch.object(g,'rpc',return_value={'digest':'a','online':True}),patch.object(g,'ollama',return_value={'models':[]}) as call:
   with self.assertRaises(ValueError):g.process(g.state()['queue'][0])
   call.assert_called_once_with('ps')
