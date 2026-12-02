import json,sqlite3,tempfile,time,unittest,subprocess
from pathlib import Path
from unittest.mock import patch
from core import dynamic_layout as d
from publisher_local.queue_local import Queue
from publisher_local.hybrid_sync import HybridOutbox
from publisher_local.hybrid_client import save_config
from publisher_local.hybrid_sync_worker import sync_once,_proxy,enqueue_source_candidate
class SemanticTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name);self.source=self.root/'source';self.home=self.root/'publisher';(self.source/'sessions').mkdir(parents=True)
  self.q=Queue(self.home,self.source);self.addCleanup(self.q.db.close);self.o=HybridOutbox(self.home/'queue.sqlite3');self.addCleanup(self.o.close)
  save_config(self.home,'https://vps.example.com','private-pairing-token',True,True);self.f=self.source/'sessions'/'source.ts';self.f.write_bytes(b'original test');self.ident='a'*32
  self.plan=[dict(start=0,end=10,mode='reaction',confidence=.95,reason='jogo e webcam observados',camera=[0,.1,.3,.3]),dict(start=10,end=20,mode='solo',confidence=.96,reason='conversa sem conteúdo concorrente',camera=[0,.1,.3,.3])]
 def test_validation(self):
  self.assertEqual(len(d.validate_context(self.plan,20)),2)
  self.assertEqual(d.validate_context([dict(self.plan[0],end=999)],20),[])
  self.assertEqual(d.validate_context([dict(self.plan[0],confidence=.5)],20),[])
  self.assertEqual(d.validate_context([dict(self.plan[0],mode='wrong')],20),[])
  self.assertEqual(d.validate_context([dict(self.plan[0],start=float('nan'))],20),[])
 def test_context_not_just_motion(self):
  c=(0,.1,.3,.3);f=(.08,.15,.08,.1)
  self.assertEqual(d.contextual_mode('reaction',(f,),c,self.plan[1]),('solo',c))
  self.assertEqual(d.contextual_mode('reaction',(),c,self.plan[1]),('reaction',c))
  self.assertEqual(d.contextual_mode('reaction',(f,),c,dict(self.plan[0],mode='group')),('reaction',c))
  self.assertEqual(d.contextual_mode('reaction',(f,(.2,.2,.07,.08)),c,dict(self.plan[0],mode='group')),('group',c))
 def test_early_context_before_final_and_identity(self):
  now=time.time();eid=enqueue_source_candidate(self.q,self.ident,[self.f],0,20,{'score':90,'duration':20,'media_consent':True},now=now)
  row=self.o.db.execute('SELECT * FROM hybrid_events WHERE event_id=?',(eid,)).fetchone()
  self.o.mark_attempt(eid,now=now);self.o.mark_sent(eid,now=now,poll_after=1)
  answer={'clip_id':self.ident,'digest':row['digest'],'revision':row['revision'],'state':'INFER','layout_scenes':self.plan}
  class Client:
   def candidate_status(_,ident):return answer
  sync_once(self.q,Client(),now=now+5)
  self.assertEqual(d.read_source_context(self.home,self.ident,[self.f],0,20)[0],'READY')
  self.assertEqual(self.o.db.execute('SELECT state FROM hybrid_events WHERE event_id=?',(eid,)).fetchone()[0],'SENT')
  self.assertEqual(d.read_source_context(self.home,self.ident,[self.f],1,20)[0],'UNAVAILABLE')
  self.f.write_bytes(b'changed');self.assertEqual(d.read_source_context(self.home,self.ident,[self.f],0,20)[0],'UNAVAILABLE')
  self.o.tombstone(self.ident);self.assertNotEqual(d.read_source_context(self.home,self.ident,[self.f],0,20)[0],'READY')
 def test_proxy_exact_window(self):
  subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','testsrc2=s=960x540:r=24:d=6','-f','lavfi','-i','sine=frequency=440:duration=6','-c:v','libx264','-preset','ultrafast','-threads','2','-c:a','aac','-f','mpegts',str(self.f)],check=True)
  p=_proxy(self.q,{'event_id':'b'*32},None,{'files':[{'path':str(self.f)}],'offset':1,'duration':4})
  probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_format','-show_streams','-of','json',str(p)]))
  self.assertLess(p.stat().st_size,32*1024*1024);self.assertAlmostEqual(float(probe['format']['duration']),4,delta=.25)
  self.assertTrue(any(x['codec_type']=='audio' for x in probe['streams']))
if __name__=='__main__':unittest.main()
