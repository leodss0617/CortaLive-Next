import unittest,tempfile
from pathlib import Path
from core import context_v27 as c, story_cursor as sc, render_queue_v28 as q
class TenMinute(unittest.TestCase):
 def setUp(self):
  self.d=tempfile.TemporaryDirectory()
  path=Path(self.d.name)/'seg.ts';path.touch()
  self.segs=[{'dur':20,'path':str(path),'connection':'connection_01'} for i in range(70)]
 def tearDown(self):self.d.cleanup()
 def test_cap_continuing(self):
  plan=c.plan_story(self.segs,15,1400,continuation=lambda *_:True)
  self.assertEqual(plan[2],600)
  self.assertTrue(plan[-1])
 def test_early_end(self):
  plan=c.plan_story(self.segs,15,1400,continuation=lambda _,t:t<120)
  self.assertEqual(plan[2],120)
  self.assertFalse(plan[-1])
 def test_before_cap_waits(self):
  self.assertIsNone(c.plan_story(self.segs[:29],15,580,continuation=lambda *_:True))
 def test_next_part(self):
  plan=c.plan_story(self.segs,600,1400,previous_end=600,resume=True,continuation=lambda *_:True)
  self.assertEqual((plan[2],plan[3],plan[4]),(600,600,1200))
 def test_fresh_window(self):self.assertGreater(q.MAX_AUTO_SOURCE_AGE,600)
 def test_bound_durable(self):
  p=Path(self.d.name)/'checkpoint.json'
  s=sc.open_story(p,10,'connection_01',88,'a'*32,not_before=305,review_from=270)
  self.assertEqual(sc.limit_story(p,s,609),s)
  b=sc.limit_story(p,s,610);self.assertIs(b.bounded,True)
  self.assertEqual(b.end,610)
  self.assertEqual(sc.load(p),b)
  self.assertIsNone(sc.finish_probe(b))
 def test_deferred_worker_caps_without_semantic_proof(self):
  from core import story_live
  from types import SimpleNamespace
  from unittest.mock import Mock
  root=Path(self.d.name);jid='b'*32;cid='c'*32
  folder=root/'sessions'/jid;folder.mkdir(parents=True)
  path=folder/f'single-auto-{cid}.json'
  sc.open_story(path,0,'connection_01',88,cid,not_before=298,review_from=245)
  renderer=Mock(return_value=cid)
  eng=SimpleNamespace(DATA=root,qry=lambda *a:None,render_confirmed_story=renderer)
  state=story_live.step(eng,jid,self.segs,expected_clip=cid)
  self.assertEqual((state.status,state.clip_id,state.end),('capped',cid,600))
  self.assertTrue(renderer.call_args.kwargs['bounded'])
  self.assertEqual(renderer.call_args.kwargs['probes'],())
  self.assertEqual(renderer.call_args.args[3:5],(0,600))
 def test_capped_state_does_not_claim_end(self):
  p=Path(self.d.name)/'checkpoint.json'
  s=sc.open_story(p,0,'connection_01',88,'a'*32)
  b=sc.limit_story(p,s,1000)
  self.assertEqual(b.end,600)
  self.assertEqual(b.proof,())
  self.assertTrue(b.bounded)
