import unittest,tempfile
from concurrent.futures import ThreadPoolExecutor
from first_lock import reserve,require,reserve_binding,require_binding
class Tests(unittest.TestCase):
 def setUp(self):
  self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup);self.root=self.t.name
 def test_race(self):
  def attempt(i):
   try: reserve(self.root,16,format(i,'064x'));return 1
   except FileExistsError:return 0
  with ThreadPoolExecutor(max_workers=16) as e:self.assertEqual(sum(e.map(attempt,range(64))),1)
 def test_changed(self):
  reserve(self.root,16,'a'*64);self.assertRaises(ValueError,require,self.root,16,'b'*64)
 def test_missing(self):self.assertRaises(FileNotFoundError,require,self.root,16,'a'*64)
 def test_week(self):self.assertRaises(ValueError,reserve,self.root,15,'a'*64)
 def test_binding(self):
  reserve(self.root,16,'a'*64);reserve_binding(self.root,16,'a'*64,'b'*64);require_binding(self.root,16,'a'*64,'b'*64);self.assertRaises(ValueError,require_binding,self.root,16,'a'*64,'c'*64);self.assertRaises(FileExistsError,reserve_binding,self.root,16,'a'*64,'c'*64)
if __name__=='__main__':unittest.main()
