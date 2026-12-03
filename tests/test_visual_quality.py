import unittest,tempfile,subprocess
from pathlib import Path
from core import dynamic_layout as d
class QualityTests(unittest.TestCase):
 def test_no_added_zoom_on_close_webcam(self):
  cam=(0,.57,.28,.43);face=(.04,.61,.21,.32)
  s=d.Scene(0,10,'reaction',(face,),cam,effect='closeup')
  self.assertEqual(d.band_position(s),440)
  g=d.graph([s],1920,1080,brand=False)
  self.assertIn('crop=536:466:0:614',g)
  self.assertNotIn('zoompan',g)
 def test_single_camera_context_veto_and_mixed_context(self):
  a=dict(start=0,end=55,mode='solo',confidence=.90,camera=[])
  self.assertTrue(d.context_camera_policy([a],90)[0])
  b=dict(start=55,end=90,mode='reaction',confidence=.95,camera=[0,.55,.28,.4])
  self.assertFalse(d.context_camera_policy([a,b],90)[0])
 def test_actual_video_black_rejected_normal_passes(self):
  with tempfile.TemporaryDirectory() as td:
   p=Path(td)
   for name,src in [('bad','color=black:s=720x1280:r=24:d=3'),('good','testsrc2=s=720x1280:r=24:d=3')]:
    f=p/(name+'.mp4')
    subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i',src,'-c:v','libx264','-preset','ultrafast','-threads','2',str(f)],check=True)
    self.assertEqual(d.output_quality(f,[d.Scene(0,3,'solo')],3),'BLACK_SCREEN' if name=='bad' else '')
if __name__=='__main__':unittest.main()
