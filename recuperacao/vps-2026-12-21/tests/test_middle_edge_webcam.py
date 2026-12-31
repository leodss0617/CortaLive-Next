from unittest import TestCase
from core import middle_edge_webcam as m,dynamic_layout as d
import numpy as np
class MiddleEdge(TestCase):
 def test_moving_dark_box_without_face_never_creates_camera(self):
  rows=[]
  for i in range(9):
   g=np.zeros((360,640),np.uint8)+6
   g[96:173,:141]=20
   g[173:188,:141]=55
   g[115:145,30+i:60+i]=95
   g[:,200:]=35 if i%2 else 110
   rows.append((i*3.,(),g))
  self.assertEqual(m.detect([g for _,_,g in rows]),())
  self.assertIsNone(m.timeline(d,rows,27.))
 def test_blank_frames_or_source_gap_abstain(self):
  g=np.zeros((360,640),np.uint8)
  self.assertEqual(m.detect([g]*10),())
  self.assertFalse(m.prove_known((0,.27,.22,.21),[g]*10))
  self.assertIsNone(m.timeline(d,[(0.,(),g),(3.,(),g),(30.,(),g),(33.,(),g)],36.))
