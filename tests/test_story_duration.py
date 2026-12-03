import tempfile,unittest
from pathlib import Path
from core import context_v27 as c

class StoryDurationTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.segs=[]
  folder=Path(self.tmp.name)/'connection_01';folder.mkdir()
  for i in range(40):
   p=folder/f'{i}.ts';p.write_bytes(b'test')
   self.segs.append(dict(path=str(p),dur=15.,score=95,connection='connection_01'))
 def test_short_story_and_wait_for_real_end(self):
  p=c.plan_story(self.segs[:10],60,150,continuation=lambda s,t:False)
  self.assertEqual(p[2:],(90.,0.,90.,False))
  self.assertIsNone(c.plan_story(self.segs[:10],60,150,continuation=lambda s,t:True))
 def test_variable_and_maximum_contiguous(self):
  p=c.plan_story(self.segs,60,600,continuation=lambda s,t:t<180)
  self.assertEqual(p[2:],(180.,0.,180.,False))
  p=c.plan_story(self.segs,60,600,continuation=lambda s,t:True)
  self.assertEqual(p[2:],(300.,0.,300.,True))
  q=c.plan_story(self.segs,300,600,previous_end=300,resume=True,continuation=lambda s,t:t<435)
  self.assertEqual(q[2:],(135.,300.,435.,False))
 def test_disconnect_and_live_end(self):
  for s in self.segs[8:]:s['connection']='connection_02'
  p=c.plan_story(self.segs,60,600,continuation=lambda s,t:True)
  self.assertEqual(p[2:],(120.,0.,120.,False))
  p=c.plan_story(self.segs[:10],130,150,final=True,previous_end=120,resume=True,continuation=lambda s,t:True)
  self.assertEqual(p[2:],(20.,130.,150.,False))
 def test_needs_lookahead_and_does_not_confuse_pause(self):
  from unittest.mock import patch
  self.assertIsNone(c.plan_story(self.segs[:7],60,105,continuation=lambda s,t:False))
  with patch.object(c,'quiet_fraction',side_effect=[.9,.1]):
   self.assertTrue(c.story_continues(self.segs,90))
  with patch.object(c,'quiet_fraction',side_effect=[.9,.9]):
   self.assertFalse(c.story_continues(self.segs,90))
  with patch.object(c,'quiet_fraction',side_effect=[None,.9]):
   self.assertTrue(c.story_continues(self.segs,90))
 def test_actual_audio_pause_and_following_speech(self):
  import subprocess
  f=Path(self.tmp.name)/'audio.wav'
  subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','sine=frequency=440:duration=10','-f','lavfi','-i','anullsrc=r=44100:cl=mono:d=12','-f','lavfi','-i','sine=frequency=440:duration=28','-filter_complex','[0:a][1:a][2:a]concat=n=3:v=0:a=1','-c:a','pcm_s16le',str(f)],check=True)
  self.assertTrue(c.story_continues([dict(path=str(f),dur=50.,connection='a')],16))
 def test_continuation_checkpoint(self):
  from types import SimpleNamespace
  from core import render_queue_v28 as q
  e=SimpleNamespace(DATA=Path(self.tmp.name))
  q._save_story_resume(e,'job',('story_resume',300.,94.))
  self.assertEqual(q._read_story_resume(e,'job'),('story_resume',300.,94.))
  q._save_story_resume(e,'job',None)
  self.assertIsNone(q._read_story_resume(e,'job'))
 def test_previous_clip_does_not_overlap(self):
  p=c.plan_story(self.segs,100,600,previous_end=90,continuation=lambda s,t:False)
  self.assertEqual(p[3],90)
if __name__=='__main__':unittest.main()
