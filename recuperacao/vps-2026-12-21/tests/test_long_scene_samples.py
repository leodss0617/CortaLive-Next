import subprocess,tempfile
from pathlib import Path
from unittest import TestCase
from core import framing_review as fr
class LongSceneSamples(TestCase):
 def test_short_scene_gets_three_verified_pairs_without_lowering_threshold(self):
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp)
   for name,hue in [('src',''),('same',''),('wrong',',negate')]:
    subprocess.run(['ffmpeg','-v','error','-nostdin','-y','-f','lavfi','-i','testsrc2=s=320x180:r=24:d=10'+hue,'-an','-c:v','libx264','-preset','ultrafast','-threads','1',str(p/(name+'.mp4'))],check=True)
   old=[.9];rect=(0.,0.,1.,1.)
   # A real short scene on the old eight-second comparison grid provides
   # one sample; seek real distinct positions for both inputs.
   for name,expect_good in [('same',True),('wrong',False)]:
    compare=fr._local_compare_pairs(p/'src.mp4',p/(name+'.mp4'),0,0.,10.,[0.],rect,rect)
    self.assertGreaterEqual(len(compare),3)
    self.assertEqual(sum(v>=.25 for v in compare)>=3,expect_good)
   self.assertEqual(fr._local_compare_pairs(p/'src.mp4',p/'not-there.mp4',0,0.,10.,[0.],rect,rect),[])
