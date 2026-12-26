import unittest,subprocess
from core.studio_canvas import scene_frame_fields,cover_filter
class FreeFrame(unittest.TestCase):
 def test_zoom_boundaries(self):
  for z in (.25,.5,1,2,3):
   self.assertEqual(scene_frame_fields({'frameCrop':{'x':.5,'y':.5,'zoom':z}})['frameCrop']['zoom'],z)
  for z in (.24,3.01):
   with self.assertRaises(ValueError):scene_frame_fields({'frameCrop':{'x':.5,'y':.5,'zoom':z}})
 def test_zoom_out_and_position_render(self):
  for x,y in ((0,0),(1,1),(.5,.5)):
   f=cover_filter({'frameCrop':{'x':x,'y':y,'zoom':.5}},200,200)
   b=subprocess.check_output(['ffmpeg','-v','error','-f','lavfi','-i','color=c=red:s=200x200:d=0.1','-vf',f,'-frames:v','1','-pix_fmt','rgb24','-f','rawvideo','-'])
   self.assertEqual(len(b),200*200*3)
   def red(a,b_):q=(b_*200+a)*3;return b[q]>200 and b[q+1]<25
   self.assertTrue(red(int(x*100)+50,int(y*100)+50))
   self.assertFalse(red(199 if x==0 else 0,199 if y==0 else 0))
if __name__=='__main__':unittest.main()
