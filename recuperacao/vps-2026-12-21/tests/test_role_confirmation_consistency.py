from unittest import TestCase
import numpy as np
from core import dynamic_layout as layout,role_guard_new as role,framing_review as review

class RoleConsistency(TestCase):
 def rows(self,n):
  gray=np.zeros((180,320),dtype=np.uint8)
  solo=[(.42,.28,.15,.30,.98)]
  multi=[(.30,.25,.15,.30,.98),(.58,.25,.15,.30,.98)]
  return [(i*8,[],solo if 2<=i<2+n else multi,gray) for i in range(n+4)]
 def test_three_observations_never_propose_a_solo_that_final_guard_must_reject(self):
  rows=self.rows(3); duration=len(rows)*8
  base=[layout.Scene(0,duration,'content',preserve=True)]
  decisions=role.decisions(rows)
  self.assertEqual(sum(r[1]=='solo' for r in decisions),3)
  p=role.correct(layout,None,.125,base,duration,rows=rows) or base
  self.assertEqual(p,review._protect_unverified_solo(layout,p,1280,720,decisions))
  self.assertFalse(any(s.mode=='solo' for s in p))
 def test_four_observations_still_enable_proven_solo(self):
  rows=self.rows(4);duration=len(rows)*8
  base=[layout.Scene(0,duration,'content',preserve=True)]
  decisions=role.decisions(rows)
  p=role.correct(layout,None,.125,base,duration,rows=rows)
  self.assertTrue(p and any(s.mode=='solo' for s in p))
  self.assertEqual(p,review._protect_unverified_solo(layout,p,1280,720,decisions))
