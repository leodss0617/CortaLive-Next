import unittest
import numpy as np
from core import dynamic_layout as L
def make(rect,seed=3):
    x,y,w,h=rect
    rng=np.random.default_rng(seed)
    rows=[]
    for t in (1,3,5,7,9):
        a=rng.integers(20,44,(360,640),dtype=np.uint8)
        a[y:y+h,x:x+w]=rng.integers(145,190,(h,w),dtype=np.uint8)
        rows.append((t,(),a))
    return rows
def norm(rect):
    return tuple(v/q for v,q in zip(rect,(640,360,640,360)))
class CameraBoundsTest(unittest.TestCase):
    def test_seven_positions_match_four_edges(self):
        for x,y in ((7,7),(413,7),(7,233),(413,233),(210,7),(210,233),(210,116)):
            actual=(x,y,213,120)
            proposal=(max(0,x-5),max(0,y-5),223,130)
            p=[L.Scene(0,10,'reaction',camera=norm(proposal),preserve=True)]
            s=L.protect_camera_pixels(p,make(actual))[0]
            self.assertEqual(tuple(round(v*q) for v,q in zip(s.camera,(640,360,640,360))),actual)
    def test_edge_touch_and_no_false_camera(self):
        p=[L.Scene(0,10,'reaction',camera=norm((0,0,220,127)),preserve=True)]
        s=L.protect_camera_pixels(p,make((0,0,213,120)))[0]
        self.assertEqual(tuple(round(v*q) for v,q in zip(s.camera,(640,360,640,360))),(0,0,213,120))
        p=[L.Scene(0,10,'content',preserve=True)]
        self.assertFalse(L.protect_camera_pixels(p,make((7,7,213,120)))[0].camera)
    def test_no_proof_retains_original(self):
        rng=np.random.default_rng(2)
        rows=[(t,(),rng.integers(20,220,(360,640),dtype=np.uint8)) for t in (1,3,5,7,9)]
        p=[L.Scene(0,10,'reaction',camera=norm((0,0,220,127)),preserve=True)]
        self.assertEqual(L.protect_camera_pixels(p,rows)[0].camera,p[0].camera)
    def test_one_frame_not_enough(self):
        p=[L.Scene(0,10,'reaction',camera=norm((0,0,220,127)),preserve=True)]
        self.assertEqual(L.protect_camera_pixels(p,make((7,7,213,120))[:1])[0].camera,p[0].camera)
if __name__=='__main__':unittest.main()
