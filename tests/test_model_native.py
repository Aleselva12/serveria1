import unittest
from unittest.mock import patch

from core import model_trials as t
from core import native_gpu as n


class Native(unittest.TestCase):
 def test_cpu(self):
    m=n.Monitor('qwen4:35b-a3b')
    m.samples=[dict(mib=22000,busy=0)]
    self.assertFalse(m.finish()['verified'])
 def test_unavailable(self):
    with patch.object(n,'SOCK','dummy'),patch.object(n,'rpc',side_effect=OSError),patch.object(t,'_save'):
        r=t.run_trial('local',n.NAME,'test')
        self.assertEqual(r['status'],'failed')
        self.assertFalse(r['gpu']['verified'])
 def test_other_machine(self):
    with patch.object(n,'SOCK','dummy'),patch.object(n,'rpc') as rpc,patch.object(t,'_save'):
        t.run_trial('worker','m','worker',chat=lambda *args:{},declared=lambda *args:{})
        rpc.assert_not_called()
 def test_metadata(self):
    self.assertEqual(t._declared('local',n.NAME)['context_max'],4096)
