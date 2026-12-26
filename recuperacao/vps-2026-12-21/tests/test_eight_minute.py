import unittest,tempfile
from pathlib import Path
from core import context_v27 as c,story_cursor as sc
class Eight(unittest.TestCase):
 def test_limit(self):
  self.assertEqual(c.MAX_STORY_SECONDS,480)
  with tempfile.TemporaryDirectory() as t:
   seg=[{'dur':20,'connection':'connection_01','path':Path(t)/('s'+str(i))} for i in range(40)]
   for row in seg:row['path'].touch()
   value=c.plan_story(seg,0,800,resume=True,continuation=lambda *_:True)
   self.assertEqual(value[-2],480)
   self.assertTrue(value[-1])
   early=c.plan_story(seg,0,800,resume=True,continuation=lambda *_:False)
   self.assertLess(early[-2],480)
   self.assertFalse(early[-1])
 def test_pending_and_old_history(self):
  with tempfile.TemporaryDirectory() as t:
   p=Path(t)/'active.json'
   v=sc.open_story(p,10.,'connection_01',90.,'a'*32)
   self.assertEqual(sc.limit_story(p,v,489.9),v)
   u=sc.limit_story(p,v,700.)
   self.assertEqual(u.end,490.)
   self.assertTrue(u.bounded)
   self.assertEqual(sc.load(p),u)
   old=sc.replace(u,end=610.)
   sc._write(p,old)
   self.assertEqual(sc.load(p),old)
   self.assertEqual(sc.limit_story(p,old,700.).end,490.)
if __name__=='__main__':unittest.main()
