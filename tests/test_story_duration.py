import tempfile,unittest
from pathlib import Path
from core import context_v27 as c

class StoryDurationTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.segs=[]
  folder=Path(self.tmp.name)/'connection_01';folder.mkdir()
  for i in range(40):
   p=folder/f'{i}.ts';p.write_bytes(b'test')
   self.segs.append(dict(path=str(p),dur=15.,score=95,connection='connection_01'))
 def test_short_story_and_wait_for_real_end(self):
  p=c.plan_story(self.segs[:10],60,150,continuation=lambda s,t:False)
  self.assertEqual(p[2:],(60.,15.,75.,False))
  self.assertIsNone(c.plan_story(self.segs[:10],60,150,continuation=lambda s,t:True))
 def test_variable_and_maximum_contiguous(self):
  p=c.plan_story(self.segs,60,600,continuation=lambda s,t:t<180)
  self.assertEqual(p[2:],(165.,15.,180.,False))
  p=c.plan_story(self.segs,60,600,continuation=lambda s,t:True)
  self.assertEqual(p[2:],(300.,15.,315.,True))
  q=c.plan_story(self.segs,315,600,previous_end=315,resume=True,continuation=lambda s,t:t<435)
  self.assertEqual(q[2:],(120.,315.,435.,False))
 def test_disconnect_and_live_end(self):
  for s in self.segs[8:]:s['connection']='connection_02'
  p=c.plan_story(self.segs,60,600,continuation=lambda s,t:True)
  self.assertEqual(p[2:],(105.,15.,120.,False))
  p=c.plan_story(self.segs[:10],130,150,final=True,previous_end=120,resume=True,continuation=lambda s,t:True)
  self.assertEqual(p[2:],(20.,130.,150.,False))
 def test_previous_clip_does_not_overlap(self):
  p=c.plan_story(self.segs,100,600,previous_end=90,continuation=lambda s,t:False)
  self.assertEqual(p[3],90)
if __name__=='__main__':unittest.main()
