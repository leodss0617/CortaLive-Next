import os,sys,tempfile,unittest,subprocess,time
from unittest import mock
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from core import engine
class EngineTests(unittest.TestCase):
 def test_urls(self):
  self.assertEqual(engine.normalize_url('https://www.kick.com/channel'),'kick')
  self.assertEqual(engine.normalize_url('https://www.youtube.com/live/abc'),'youtube')
  for u in ('https://localhost/','http://twitch.tv/abc','https://twitch.tv.evil.invalid/a','https://u:p@kick.com/a','ftp://tiktok.com/user'):
   with self.assertRaises(ValueError):engine.normalize_url(u)
 def test_manual_monitor_pause_and_resume_preserve_job_id(self):
  job={'id':'a'*32,'state':'CAPTURING','stop':0,'pause_requested':0}
  writes=[]
  with mock.patch.object(engine,'qry',side_effect=lambda sql,params=(),one=False: job.copy() if 'FROM jobs' in sql else None), mock.patch.object(engine,'exe',side_effect=lambda sql,params=(): writes.append((sql,params)) or 1):
   self.assertEqual(engine.pause_manual_job(job['id'])['state'],'PAUSING')
   self.assertIn('pause_requested=1',writes[-1][0])
   job['state']='PAUSED';job['pause_requested']=1
   self.assertEqual(engine.resume_manual_job(job['id'])['id'],job['id'])
   self.assertIn('QUEUED',writes[-1][0])


 def test_paused_manual_job_survives_boot_and_resumes_with_same_id(self):
  with tempfile.TemporaryDirectory() as temp:
   db_path=Path(temp)/'next.sqlite3'
   with mock.patch.object(engine,'DB',db_path):
    conn=engine.db()
    conn.execute('INSERT INTO jobs (id,url,platform,state,message,created,updated,pause_requested) VALUES (?,?,?,?,?,?,?,?)',('c'*32,'https://kick.com/test','kick','CAPTURING','pause pending',1,1,1))
    conn.commit();conn.close()
    engine.recover_jobs_after_boot()
    paused=engine.qry('SELECT * FROM jobs WHERE id=?',('c'*32,),True)
    self.assertEqual(paused['state'],'PAUSED')
    self.assertEqual(paused['pause_requested'],1)
    self.assertEqual(engine.resume_manual_job('c'*32)['id'],'c'*32)
    resumed=engine.qry('SELECT * FROM jobs WHERE id=?',('c'*32,),True)
    self.assertEqual(resumed['state'],'QUEUED')
    self.assertEqual(resumed['pause_requested'],0)

 def test_manual_pause_rejects_followed_channel_job(self):
  job={'id':'b'*32,'state':'CAPTURING','stop':0,'pause_requested':0}
  with mock.patch.object(engine,'qry',side_effect=[job,{'channel_id':'c'*32}]):
   with self.assertRaisesRegex(ValueError,'monitoramentos'):
    engine.pause_manual_job(job['id'])

 def test_signal(self):
  with tempfile.TemporaryDirectory() as temp:
   f=Path(temp)/'sample.mp4'
   subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-y','-f','lavfi','-i','color=c=black:s=320x180:r=10','-f','lavfi','-i','sine=frequency=450:sample_rate=16000','-t','6','-c:v','libx264','-preset','ultrafast','-c:a','aac',str(f)],check=True,timeout=30)
   history=[];score,duration=engine.score_segment(f,history)
   self.assertGreater(score,0);self.assertGreater(duration,5);self.assertEqual(len(history),1)
 def test_auth_not_default(self):
  self.assertGreater(len(engine.KEY),35)
if __name__=='__main__':unittest.main()
