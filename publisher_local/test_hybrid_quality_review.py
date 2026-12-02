import contextlib,json,sqlite3,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from datetime import timezone
from publisher_local import gemini_worker as w,gemini_api as api,context_worker as cw
from publisher_local.queue_local import Queue,digest
from publisher_local.hybrid_sync import HybridOutbox
from publisher_local.hybrid_client import save_config

class QualityReviewTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();root=Path(self.temp.name);self.q=Queue(root/'pub',root/'source');self.ident='a'*32
  (self.q.source/'clips').mkdir(parents=True);video=self.q.source/'clips'/'proxy.mp4';video.write_bytes(b'fixture');self.sha=digest(video)
  self.q.db.execute("INSERT INTO clips(id,filename,digest,score,duration,caption,created,state,source_name) VALUES(?,?,?,99,90,'caption',1,'REVIEW','Streamer')",(self.ident,'proxy.mp4',self.sha));self.q.db.commit();w.init(self.q)
  self.row=self.q.db.execute('SELECT * FROM clips').fetchone()
  with contextlib.closing(sqlite3.connect(self.q.source/'next.sqlite3')) as db,db:
   db.execute('CREATE TABLE clips(id TEXT)');db.execute('INSERT INTO clips VALUES(?)',(self.ident,))
  with contextlib.closing(sqlite3.connect(self.q.source/'hybrid.sqlite3')) as db,db:
   db.execute('CREATE TABLE hybrid_candidates(clip_id TEXT,digest TEXT,state TEXT)');db.execute("INSERT INTO hybrid_candidates VALUES(?,?,'PENDING')",(self.ident,self.sha))
  self.bad={'titles':['Título contextual número um','Outra opção de título','Terceiro título possível'],'best_title_index':0,'caption':'Legenda factual','hashtags':['#Games','#Live','#Clipes','#Reacao','#Momento'],'description':'Resumo factual','quality_score':85,'engagement_score':80,'category':'games','main_subject':'corrida','summary':'Uma corrida aparece.','start_seconds':0,'end_seconds':90,'cut_incomplete':False,'speaker_distinction':'uncertain','evidence':[{'start_seconds':1,'end_seconds':5,'text':'Começo da corrida','confidence':0.9}],'continuity_candidate_ids':[],'continuity_confidence':0.0,'continuity_reason':''}
  self.good=json.loads(json.dumps(self.bad));self.good['evidence'].append({'start_seconds':86,'end_seconds':88,'text':'Fim da corrida','confidence':0.9})
 def tearDown(self):self.q.db.close();self.temp.cleanup()
 def test_one_pass_retains_prior_and_uses_existing_remote(self):
  w._save(self.q,self.row,'GENERATING',100,remote='files/test',attempts=1)
  self.assertTrue(w.schedule_quality_pass(self.q,self.row,self.bad,101,remote='files/test'))
  self.assertFalse(w.schedule_quality_pass(self.q,self.row,self.bad,102,remote='files/test'))
  self.assertEqual(tuple(self.q.db.execute('SELECT state,remote_name FROM gemini_work').fetchone()),('INFER','files/test'))
  w._save(self.q,self.row,'CLEANUP',103,remote='files/test',error='INVALID_STRUCTURED_RESULT')
  self.assertEqual(json.loads(self.q.db.execute('SELECT result_json FROM gemini_work').fetchone()[0]),self.bad)
 def test_approved_result_wins_and_no_automatic_approval(self):
  w._save(self.q,self.row,'DONE',100,result=json.dumps(self.bad));self.assertTrue(w.schedule_quality_pass(self.q,self.row,self.bad,101))
  w._save(self.q,self.row,'CLEANUP',103,remote='files/test',result=json.dumps(self.good))
  self.assertEqual(json.loads(self.q.db.execute('SELECT result_json FROM gemini_work').fetchone()[0]),self.good)
  self.assertEqual(self.q.db.execute('SELECT state FROM clips').fetchone()[0],'REVIEW')
  self.assertEqual(self.q.db.execute('SELECT count(*) FROM zernio_submissions').fetchone()[0],0)
 def test_expired_pass_restores_first_result(self):
  w._save(self.q,self.row,'DONE',100,result=json.dumps(self.bad));self.assertTrue(w.schedule_quality_pass(self.q,self.row,self.bad,101));self.assertTrue(w._expire_quality_pass(self.q,2000));r=self.q.db.execute('SELECT state,result_json FROM gemini_work').fetchone();self.assertEqual(r['state'],'DONE');self.assertEqual(json.loads(r['result_json']),self.bad)
 def test_hybrid_analysis_is_not_duplicated_on_phone(self):
  save_config(self.q.home,'https://hybrid.example.com','x'*20,True,True)
  outbox=HybridOutbox(self.q.home/'queue.sqlite3');outbox.enqueue_candidate(self.ident,self.sha,{'filename':'proxy.mp4','media_consent':True},now=1);outbox.close();self.assertEqual(cw.hybrid_owned_ids(self.q),{self.ident})
  self.q.db.execute("UPDATE hybrid_events SET state='FAILED'");self.q.db.commit();self.assertEqual(cw.hybrid_owned_ids(self.q),set())
 def test_completed_quality_pass_does_not_schedule_again(self):
  w._save(self.q,self.row,'DONE',100,result=json.dumps(self.bad));self.assertTrue(w.schedule_quality_pass(self.q,self.row,self.bad,101));w._save(self.q,self.row,'DONE',102,result=json.dumps(self.bad));self.assertFalse(w.schedule_quality_pass(self.q,self.row,self.bad,103))
