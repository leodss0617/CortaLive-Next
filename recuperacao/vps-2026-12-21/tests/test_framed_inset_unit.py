from unittest import TestCase
from core import dynamic_layout as d,framed_inset
import numpy as np

class FramedInsetTests(TestCase):
 def rows(self):
  out=[]
  for i in range(9):
   g=np.zeros((360,640),np.uint8)+20
   # Bright, fully edged synthetic frame, no human.
   g[65:149,32:181]=215
   g[68:146,35:178]=50+25*(i%4)
   g[52:302,198:610]=180
   out.append((i*4.,(),g))
  return out
 def test_exact_rectangle_measured_without_guessing_camera_from_it(self):
  rows=self.rows()
  self.assertEqual(framed_inset.measured_box([g for _,_,g in rows],(0.,.18,.31,.233),1920,1080),(32,65,181,149))
  plan=[d.Scene(0,36,'reaction',camera=(0.,.18,.31,.233),preserve=True)]
  self.assertEqual(d.stabilize_framed_inset(plan,rows,1920,1080),plan)
 def test_missing_source_coverage_or_non_auto_preserved(self):
  rows=self.rows()
  plan=[d.Scene(0,80,'reaction',camera=(0.,.18,.31,.233),preserve=True)]
  self.assertEqual(d.stabilize_framed_inset(plan,rows,1920,1080),plan)
  plan=[d.Scene(0,36,'content',preserve=True)]
  self.assertEqual(d.stabilize_framed_inset(plan,rows,1920,1080),plan)
