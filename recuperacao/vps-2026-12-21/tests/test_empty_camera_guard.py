import unittest
import numpy as np
from core import dynamic_layout as L
from core import framing_review as R
CAM=(.01,.65,.33,.33)
INSIDE=(.12,.73,.08,.15)
OUTSIDE=(.61,.20,.08,.17)
def rows(times, present=(), jitter=False, outside=True):
    rng=np.random.default_rng(7);bg=rng.integers(20,230,(180,320),dtype=np.uint8)
    out=[]
    for k,t in enumerate(times):
        g=bg.copy()
        if outside:g[15:110,150:260]=rng.integers(10,245,(95,110),dtype=np.uint8)
        if jitter:g[121:173,7:105]=rng.integers(15,240,(52,98),dtype=np.uint8)
        fs=((OUTSIDE,) if outside else ()) + ((INSIDE,) if k in present else ())
        out.append((t,fs,g))
    return out
class EmptyCameraTest(unittest.TestCase):
    def test_stable_empty_inset_with_active_main_goes_full(self):
        p=[L.Scene(0,30,'reaction',camera=CAM,preserve=True)]
        result=L.protect_camera_pixels(p,rows([1,5,9,13,17,21,25,29]))
        self.assertTrue(all(not s.camera and s.mode=='content' and s.preserve for s in result))
        self.assertEqual((result[0].start,result[-1].end),(0,30))
    def test_reappearing_person_restores_original_layout(self):
        p=[L.Scene(0,40,'reaction',camera=CAM,preserve=True)]
        result=L.protect_camera_pixels(p,rows([1,5,9,13,17,21,25,29,33,37],present=(4,5,6,7,8,9)))
        self.assertEqual(result[0].mode,'content')
        self.assertTrue(result[-1].camera)
        self.assertEqual(result[0].end,result[1].start)
    def test_motion_or_face_preserves_camera(self):
        p=[L.Scene(0,30,'reaction',camera=CAM,preserve=True)]
        for s in (rows([1,5,9,13,17,21],present=range(6)),rows([1,5,9,13,17,21],jitter=True),rows([1,5,9,13,17,21],outside=False)):
            self.assertTrue(all(x.camera for x in L.protect_camera_pixels(p,s)))
    def test_gap_and_brief_occlusion_do_not_suppress(self):
        p=[L.Scene(0,30,'reaction',camera=CAM,preserve=True)]
        for s in (rows([1,5,9,13,17],present=(0,1,3,4)),rows([1,5,25])):
            self.assertTrue(all(x.camera for x in L.protect_camera_pixels(p,s)))
    def test_long_review_uses_bounded_sparse_rate(self):
        # The long path must not use dense sequential decoding at .6Hz.
        self.assertLessEqual(getattr(R,'_review_rate',lambda duration:min(1,max(.2,360/duration)))(600),.15)
if __name__=='__main__':unittest.main()
