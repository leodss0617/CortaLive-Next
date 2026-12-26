import unittest
import numpy as np
GRAY=np.zeros((180,320),np.uint8)
from core import dynamic_layout as L
class Test(unittest.TestCase):
 def test_native_preserves_camera_and_duplicate(self):
  s=L.Scene(0,12,'reaction',camera=(.01,.64,.33,.33),tracks=((0,(.1,.7,.08,.13)),(6,(.1,.7,.08,.13)),(12,(.1,.7,.08,.13))))
  p=L.protect_camera_pixels([s],[])[0]
  self.assertEqual(p.camera,s.camera)
  self.assertEqual(L.safe_upper_camera_crop(p,640,360,720,440),())
  self.assertEqual(L.reaction_layer_mask(p,640,360),'')
  self.assertNotIn('drawbox',L.graph([p],640,360,brand=False))
 def test_repeated_edge_face_expands_only_measured_region(self):
  s=L.Scene(0,12,'group',camera=(.1,.6,.26,.32))
  face=(.07,.67,.11,.18)
  p=L.protect_camera_pixels([s],[(2,(face,),GRAY),(5,(face,),GRAY),(9,(face,),GRAY)])[0]
  self.assertLessEqual(p.camera[0],.07)
  self.assertGreaterEqual(p.camera[0]+p.camera[2],.36-1e-8)
  self.assertLessEqual(p.camera[2],.36)
  self.assertEqual(p.mode,'group')
 def test_no_one_sample_expansion_or_unrelated_face(self):
  s=L.Scene(0,12,'reaction',camera=(.1,.6,.26,.32))
  p=L.protect_camera_pixels([s],[(2,((.07,.67,.11,.18),),GRAY),(5,((.7,.1,.11,.18),),GRAY)])[0]
  self.assertEqual(p.camera,s.camera)
 def test_scope_idempotent_and_no_camera_unchanged(self):
  solo=L.Scene(0,5,'solo',faces=((.4,.2,.1,.15),))
  self.assertEqual(L.protect_camera_pixels([solo],[]),[solo])
  s=L.Scene(0,12,'reaction',camera=(.1,.6,.26,.32))
  rows=[(3,((.07,.67,.11,.18),),GRAY),(6,((.07,.67,.11,.18),),GRAY)]
  first=L.protect_camera_pixels([s],rows)
  self.assertEqual(L.protect_camera_pixels(first,rows),first)
 def test_realistic_panel_seam_vetoes_face_extension(self):
  a=np.zeros((180,320),np.uint8);a[108:166,32:115]=180
  s=L.Scene(0,12,'reaction',camera=(.1,.6,.26,.32))
  f=(.15,.55,.1,.18)
  p=L.protect_camera_pixels([s],[(3,(f,),a),(6,(f,),a)])[0]
  self.assertEqual(p.camera,s.camera)
