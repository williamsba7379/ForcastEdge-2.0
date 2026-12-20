import sys, types, unittest, tempfile
from pathlib import Path
from unittest.mock import Mock
sys.modules['timestamp_custody']=types.SimpleNamespace(verify_timestamp_bundle=Mock())
sys.modules['pilot_procedure']=types.SimpleNamespace(verify_local_bundle=Mock(),verify_receipt_pilot=Mock(),grade_pilot=Mock())
import integration as m
class Gate(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
  m.pilot.verify_local_bundle.reset_mock(); m.pilot.verify_local_bundle.side_effect=None; m.pilot.verify_local_bundle.return_value=({}, {}, {})
  m.tc.verify_timestamp_bundle.reset_mock(); m.tc.verify_timestamp_bundle.side_effect=None; m.tc.verify_timestamp_bundle.return_value={'status':'TIMESTAMP_CUSTODY_VERIFIED'}
  m.pilot.verify_receipt_pilot.reset_mock(); m.pilot.verify_receipt_pilot.side_effect=None
  m.pilot.grade_pilot.reset_mock()
  self.args=[self.tmp.name,'.','commit','b.json',[{'authority':'a','request':'a.tsq'},{'authority':'b','request':'b.tsq'}],'review/repo','sha','receipt','review']
 def test_positive(self):
  self.assertEqual(m.verify(*self.args)['status'],'INTEGRATED_VERIFIED'); kw=m.tc.verify_timestamp_bundle.call_args.kwargs; self.assertEqual(kw['require_rfc3161'],2); self.assertFalse(kw['allow_rehearsal']); self.assertTrue(kw['manifest_path']); self.assertTrue(kw['snapshot_dir'])
 def test_duplicate(self):
  self.args[4][1]['authority']='a'; self.assertRaises(ValueError,m.verify,*self.args); m.tc.verify_timestamp_bundle.assert_not_called()
 def test_no_request(self):
  self.args[4][1].pop('request'); self.assertRaises(ValueError,m.verify,*self.args)
 def test_missing(self):
  (Path(self.tmp.name)/'missing-week.json').touch(); self.assertRaises(ValueError,m.verify,*self.args)
 def test_bad_source(self):
  m.pilot.verify_local_bundle.side_effect=ValueError('tamper'); self.assertRaises(ValueError,m.verify,*self.args); m.tc.verify_timestamp_bundle.assert_not_called()
 def test_bad_timestamp(self):
  m.tc.verify_timestamp_bundle.side_effect=ValueError('late'); self.assertRaises(ValueError,m.grade,*self.args,'finals'); m.pilot.grade_pilot.assert_not_called()
 def test_no_reviewer(self):
  m.pilot.verify_receipt_pilot.side_effect=ValueError('missing reviewer'); self.assertRaises(ValueError,m.grade,*self.args,'finals'); m.pilot.grade_pilot.assert_not_called()
if __name__=='__main__': unittest.main()
