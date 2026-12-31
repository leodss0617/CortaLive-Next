from pathlib import Path
from dataclasses import replace
from types import SimpleNamespace
from unittest import TestCase
import json
from core import clip_review_agents as a,dynamic_layout as d

class PerSceneReview(TestCase):
 def test_actual_third_cut_two_narrow_frames_must_not_be_approved(self):
  plan=[d.Scene(0,450,'content',preserve=True)]
  # Six measurements from the real exported third Roonald clip.
  frames=[{'at': 36.0, 'state': 'NO_NARROW_SIGNAL', 'detail_span': 0.512, 'outer_detail': 0.314, 'y': [92, 354]}, {'at': 112.5, 'state': 'NO_NARROW_SIGNAL', 'detail_span': 0.561, 'outer_detail': 0.362, 'y': [90, 377]}, {'at': 189.0, 'state': 'NO_NARROW_SIGNAL', 'detail_span': 0.559, 'outer_detail': 0.379, 'y': [86, 372]}, {'at': 261.0, 'state': 'NO_NARROW_SIGNAL', 'detail_span': 0.553, 'outer_detail': 0.343, 'y': [102, 385]}, {'at': 337.5, 'state': 'NARROW_SUSPECT', 'detail_span': 0.223, 'outer_detail': 0.041, 'y': [189, 303]}, {'at': 414.0, 'state': 'NARROW_SUSPECT', 'detail_span': 0.229, 'outer_detail': 0.045, 'y': [187, 304]}]
  self.assertEqual(a.suspect(frames),2)
  verdict=a.receipt(plan,frames,frames,{'samples':24,'unknown':0,'issues':[]},[a.signature(plan)])
  self.assertEqual(verdict['state'],'NEEDS_VISUAL_REVIEW')
 def test_two_suspects_in_one_content_scene_can_request_distinct_retry(self):
  plan=[d.Scene(0,300,'reaction',camera=(0,0,.2,.25)),d.Scene(300,450,'content',preserve=True)]
  frames=[{'at':36.,'state':'NO_NARROW_SIGNAL'},{'at':112.5,'state':'NO_NARROW_SIGNAL'},{'at':189.,'state':'NO_NARROW_SIGNAL'},{'at':261.,'state':'NO_NARROW_SIGNAL'},{'at':337.5,'state':'NARROW_SUSPECT'},{'at':414.,'state':'NARROW_SUSPECT'}]
  candidate=SimpleNamespace(apply=lambda scenes,*args:[replace(scenes[0],main_crop=(.25,0,.5,1))])
  retry=a.suggest(d,candidate,plan,frames,[(337.5,(),None)],1920,1080)
  self.assertEqual(retry[0],plan[0]);self.assertNotEqual(a.signature(retry),a.signature(plan))
  self.assertEqual(retry[1].main_crop,(.25,0,.5,1))
 def test_one_suspect_does_not_trigger_blind_retry_but_blocks_approval(self):
  plan=[d.Scene(0,450,'content',preserve=True)]
  frames=[{'at':i*60.,'state':'NARROW_SUSPECT' if i==3 else 'NO_NARROW_SIGNAL'} for i in range(6)]
  candidate=SimpleNamespace(apply=lambda *a: self.fail('single suspect must not rerender blindly'))
  self.assertIsNone(a.suggest(d,candidate,plan,frames,[(0,(),None)],1920,1080))
  self.assertEqual(a.receipt(plan,frames,frames,{'samples':9,'unknown':0,'issues':[]},[a.signature(plan)])['state'],'NEEDS_VISUAL_REVIEW')
 def test_good_frames_and_no_regression_still_verify(self):
  plan=[d.Scene(0,450,'reaction',camera=(0,0,.2,.25))]
  frames=[{'at':i*60.,'state':'NO_NARROW_SIGNAL'} for i in range(6)]
  self.assertEqual(a.receipt(plan,frames,frames,{'samples':9,'unknown':0,'issues':[]},[a.signature(plan)])['state'],'VISUAL_SAMPLES_VERIFIED')
