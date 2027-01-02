import unittest
from core.virtual_audience import evaluate, validate_report, VERSION, apply_framing
class Tests(unittest.TestCase):
 def setUp(self):
  self.frames=[(0.2,.5,.15,.1),(1.4,.52,.15,.1),(2.8,.55,.15,.1),(15,.5,.2,.2),(25,.5,.2,.2),(35,.5,.2,.2),(45,.5,.2,.2),(55,.5,.2,.2)]
  self.lines=[(0,3,'Você sabia que o jogo tem 3 desafios?'),(5,15,'O primeiro desafio é este.'),(21,33,'Agora vamos mostrar o resultado.'),(40,58,'Conseguimos terminar o desafio!')]
 def test_valid_and_deterministic(self):
  r=evaluate(60,self.lines,self.frames)
  self.assertEqual(r,evaluate(60,self.lines,self.frames))
  self.assertEqual(r['viewers'],100)
  self.assertEqual(r['state'],'ESTIMATED')
  self.assertTrue(0<=r['score']<=100)
  self.assertEqual(sum(x['viewers'] for x in r['profiles']),100)
  self.assertTrue(all(0<=x['score']<=100 for x in r['timeline']))
 def test_no_speech_does_not_invent(self):
  r=evaluate(60,[],self.frames)
  self.assertEqual(r['state'],'INSUFFICIENT')
  self.assertIsNone(r['score'])
 def test_no_frames(self):self.assertIsNone(evaluate(60,self.lines,[])['score'])
 def test_dark_start(self):
  a=evaluate(60,self.lines,self.frames)
  frames=[(t,.01,.001,0) if t<3 else (t,m,s,d) for t,m,s,d in self.frames]
  b=evaluate(60,self.lines,frames)
  self.assertLess(b['hook_score'],a['hook_score'])
  self.assertLess(b['score'],a['score'])
 def test_no_timed_risk_when_missing(self):
  r=evaluate(60,[(15,45,'Uma fala depois de começar')],self.frames)
  self.assertIsNone(r['hook_score'])
  self.assertEqual(r['state'],'PARTIAL')
 def test_report_digest_validation(self):
  r=evaluate(60,self.lines,self.frames)
  r.update(version=VERSION,clip_id='a'*32,sha256='b'*64,duration=60)
  self.assertTrue(validate_report(r,'a'*32,'b'*64,60))
  self.assertFalse(validate_report(r,'a'*32,'c'*64,60))
  r['score']=101
  self.assertFalse(validate_report(r,'a'*32,'b'*64,60))
 def test_framing_observed_penalizes_without_gating(self):
  r=evaluate(60,self.lines,self.frames);before=r['score'];r.update(clip_id='a'*32,sha256='b'*64)
  self.assertFalse(apply_framing(r,{'id':'a'*32,'sha256':'c'*64,'final_narrow':6}))
  self.assertEqual(r['score'],before)
  self.assertTrue(apply_framing(r,{'id':'a'*32,'sha256':'b'*64,'final_narrow':6}))
  self.assertLess(r['score'],before)
  self.assertIn('enquadramento',r['suggestions'][0])
 def test_candidate_does_not_alter_original(self):
  r=evaluate(60,self.lines,self.frames)
  self.assertNotIn('publish',r)
  self.assertNotIn('cut',r)
  self.assertIn('suggestions',r)
if __name__=='__main__': unittest.main()
