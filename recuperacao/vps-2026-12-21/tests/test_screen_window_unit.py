"""Synthetic fixtures exercise geometry without retaining personal media."""
from unittest import TestCase
import numpy as np,cv2
from core import adaptive_composition as a,dynamic_layout as d
from core.screen_window import window
CAM=(.05,.18,.23,.24)
def fixture(moving=False):
 rows=[]
 for i in range(8):
  g=np.full((180,320),45,np.uint8)
  # camera and separate desktop, static four boundaries; window contents change.
  g[32:76,16:90]=100;cv2.circle(g,(45+i,53),9,180,-1)
  g[32:148,99:305]=230
  g[36:144,103:143]=190
  for y in range(42,140,8):
   cv2.line(g,(107,y),(135+(i%3),y),80,1)
  g[48:138,148:295]=190
  cv2.rectangle(g,(170+i*4,65),(210+i*4,95),110,-1)
  # Decorative footer alternates between the exact same two appearances.
  if i%2:g[157:171,128:182]=220
  if moving:g[98:139,9+i%2*5:47+i%2*5]=255 if i%2 else 0
  rows.append((2+i*4,(),g))
 return rows
class ScreenWindowUnit(TestCase):
 def test_whole_separate_screen_not_internal_column(self):
  crop=window(fixture(),0,32,CAM);self.assertTrue(crop)
  x,y,w,h=crop
  self.assertLessEqual(x,99/320);self.assertGreaterEqual(x+w,305/320)
  self.assertLessEqual(y,32/180);self.assertGreaterEqual(y+h,148/180)
  self.assertLess(h,.72)
 def test_camera_remains_and_lower_window_becomes_crop(self):
  sc=d.Scene(0,32,'reaction',camera=CAM,preserve=True,native_camera=True)
  plan=a.apply([sc],fixture(),1920,1080)
  self.assertEqual(len(plan),1);self.assertEqual(plan[0].camera,CAM)
  self.assertTrue(plan[0].main_crop);self.assertLess(plan[0].main_crop[3],.72)
 def test_large_external_motion_vetoes_cropping(self):
  self.assertFalse(window(fixture(True),0,32,CAM))
 def test_mirror_and_temporal_coverage(self):
  reflected=[(t,fs,g[:,::-1].copy()) for t,fs,g in fixture()]
  rect=window(reflected,0,32,(1-CAM[0]-CAM[2],CAM[1],CAM[2],CAM[3]))
  self.assertTrue(rect);self.assertLessEqual(rect[0],15/320)
  self.assertFalse(window(fixture()[::2],0,32,CAM))
 def test_no_camera_or_plain_light_scene_abstains(self):
  self.assertFalse(window(fixture(),0,32,()))
  blank=[(t,(),np.full((180,320),200,np.uint8)) for t,_,_ in fixture()]
  self.assertFalse(window(blank,0,32,CAM))
