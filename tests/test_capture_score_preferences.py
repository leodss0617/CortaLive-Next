import contextlib,json,sqlite3,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from core import engine,render_queue_v28 as rq
from core.channel_monitor import ChannelMonitor
from publisher_local.queue_local import Queue
from publisher_local.gemini_api import usable_for_review
from publisher_local.hybrid_remote import HybridRemoteStore

class CaptureScoreTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name);self.p=patch.object(engine,'DB',self.root/'next.sqlite3');self.p.start();self.addCleanup(self.p.stop)
 def test_independent_live_and_channel_scores(self):
  a=engine.create('https://kick.com/gaules',70);b=engine.create('https://kick.com/other');self.assertEqual(engine.job_min_score(a['id']),70);self.assertEqual(engine.job_min_score(b['id']),86)
  engine.set_min_score('jobs',a['id'],60);self.assertEqual(engine.job_min_score(a['id']),60)
  with contextlib.closing(engine.db()) as c:
   class Provider:
    def resolve(self,url,platform,handle):return {'channel_key':handle,'name':handle}
   mon=ChannelMonitor(c,Provider(),lambda x:None,lambda x:None);ch=mon.add('https://kick.com/other',min_score=75)
   c.execute("INSERT INTO channel_streams(id,channel_id,channel_key,channel_name,platform,channel_url,stream_id,detected_at,job_id,updated) VALUES(?,?,?,?,?,?,?,?,?,?)",('s',ch['id'],'other','other','kick',ch['url'],'stream',1,b['id'],1));c.commit()
  self.assertEqual(engine.job_min_score(b['id']),75);engine.set_min_score('channels',ch['id'],72);self.assertEqual(engine.job_min_score(b['id']),72);engine.set_min_score('jobs',b['id'],82);self.assertEqual(engine.job_min_score(b['id']),82)
  for bad in (-1,101,True,70.5,'70'):
   with self.assertRaises(ValueError):engine.set_min_score('jobs',a['id'],bad)
 def test_restart_carries_score(self):
  a=engine.create('https://kick.com/gaules',65);engine.exe('UPDATE jobs SET state="STOPPED",stop=1 WHERE id=?',(a['id'],));b=engine.restart_stopped_job(a['id']);self.assertEqual(engine.job_min_score(b['id']),65)
 def test_schedule_uses_current_threshold(self):
  a=engine.create('https://kick.com/gaules',80);source=self.root/'block.ts';source.write_bytes(b'block');segment={'path':str(source),'dur':100,'score':70};centers=set()
  with patch.object(rq,'_engine',engine),patch.object(rq,'_enqueue',return_value=True) as enq,patch.object(rq,'_enqueue_hybrid_source'),patch.object(rq,'_persist_auto_candidate'),patch('core.context_v27.plan_story',return_value=((source,),5,90,5,95,False)):
   rq.schedule(a['id'],[segment],centers);enq.assert_not_called();engine.set_min_score('jobs',a['id'],70);rq.schedule(a['id'],[segment],centers);enq.assert_called_once();self.assertEqual(centers,{0})
 def test_low_score_admitted_to_publisher_but_not_legacy(self):
  q=Queue(self.root/'pub',self.root);(self.root/'clips').mkdir();j=engine.create('https://kick.com/gaules',70)
  try:
   for i,accepted in [('new',1),('old',0)]:
    (self.root/'clips'/f'{i}.mp4').write_bytes(i.encode());engine.exe('INSERT INTO clips(id,job_id,filename,title,score,duration,created,capture_accepted) VALUES(?,?,?,?,?,?,?,?)',(i,j['id'],f'{i}.mp4',i,70,90,time.time()+1,accepted))
   q.scan();self.assertEqual([(r['id'],r['capture_accepted']) for r in q.rows()],[('new',1)])
  finally:q.db.close()
 def test_model_quality_still_independent(self):
  result={'quality_score':85,'start_seconds':1,'end_seconds':10,'titles':['Primeiro título','Segundo título','Terceiro título'],'best_title_index':0,'caption':'Legenda','hashtags':['#Games','#Live','#Clipes','#Reacao','#Momento'],'cut_incomplete':False,'evidence':[{'start_seconds':1,'end_seconds':2,'text':'início','confidence':0.9},{'start_seconds':9,'end_seconds':10,'text':'fim','confidence':0.9}]}
  self.assertTrue(usable_for_review(result,90,70,True));self.assertFalse(usable_for_review(result,90,70));result['quality_score']=84;self.assertFalse(usable_for_review(result,90,70,True));self.assertTrue(HybridRemoteStore._metadata({'score':70,'duration':90,'capture_accepted':True})['capture_accepted'])
