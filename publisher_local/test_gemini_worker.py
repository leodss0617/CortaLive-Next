import json, sqlite3, tempfile, unittest
from datetime import timezone
from pathlib import Path
from unittest.mock import patch
from publisher_local.queue_local import Queue, digest
from publisher_local import gemini_api as api
from publisher_local import gemini_worker as worker

class GeminiWorkerTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(); root=Path(self.tmp.name); self.home=root/'home'; self.source=root/'source'; self.q=Queue(self.home,self.source)
  (self.source/'clips').mkdir(parents=True); self.video=self.source/'clips'/'a.mp4'; self.video.write_bytes(b'fake-video')
  sha=digest(self.video)
  self.q.db.execute("INSERT INTO clips(id,filename,digest,score,duration,caption,created,state,source_name) VALUES('clip-a','a.mp4',?,95,90,'old caption',1,'REVIEW','Streamer')",(sha,));self.q.db.commit()
  with sqlite3.connect(self.source/'next.sqlite3') as db: db.execute('CREATE TABLE clips(id TEXT)');db.execute("INSERT INTO clips VALUES('clip-a')")
 def tearDown(self): self.q.db.close();self.tmp.cleanup()
 def enable(self):
  return api.save_settings({'api_key':'TEST_KEY_NOT_REAL_012345678901234567890','enabled':True,'free_project_confirmed':True,'google_media_consent':True,'rpm':5,'tpm':200000,'rpd':50},self.home)
 def response(self):
  value={'titles':['Título recomendado número um','Outro título recomendado','Terceira opção contextual'],'best_title_index':0,'caption':'Legenda factual','hashtags':['#Games','#Live','#Clipes','#Reacao','#Momento'],'description':'Resumo factual','quality_score':88,'engagement_score':72,'category':'games','main_subject':'corrida','summary':'Uma corrida aparece.','start_seconds':2,'end_seconds':80,'cut_incomplete':False,'speaker_distinction':'uncertain','evidence':[{'start_seconds':3,'end_seconds':5,'text':'Início da corrida','confidence':0.8}],'continuity_candidate_ids':[],'continuity_confidence':0.0,'continuity_reason':'Sem candidatos enviados'}
  return {'candidates':[{'content':{'parts':[{'text':json.dumps(value,ensure_ascii=False)}]}}],'usageMetadata':{'promptTokenCount':12000,'candidatesTokenCount':400}}
 def test_reconcile_deletes_only_this_install_orphan_files(self):
  worker.init(self.q); ident='a'*32
  with patch.object(api,'instance_id',return_value=ident),patch.object(api,'list_files',return_value=[
    {'name':'files/orphan','displayName':'cortalive-'+ident+'-clip-digest'},
    {'name':'files/live','displayName':'cortalive-'+ident+'-clip-live'},
    {'name':'files/other','displayName':'other-app-upload'}]),patch.object(api,'delete_file') as delete:
   self.q.db.execute("INSERT INTO gemini_work(clip_id,digest,version,state,remote_name,updated) VALUES('clip-a','x',?,'INFER','files/live',1)",(worker.VERSION,));self.q.db.commit()
   worker._reconcile(self.q,self.home,100)
   delete.assert_called_once_with('files/orphan',self.home)
 def test_disabled_is_noop_and_does_not_open_network(self):
  with patch.object(api,'_connection',side_effect=AssertionError('network')): self.assertIsNone(worker.tick(self.q,100))
 def test_staged_upload_inference_cleanup_and_idempotent_result(self):
  self.enable()
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'list_files',return_value=[]),patch.object(api,'list_models',return_value={'compatible':True}),patch.object(api,'upload_video',return_value={'file':{'name':'files/file-a','uri':'https://generativelanguage.googleapis.com/files/file-a','state':'PROCESSING'}}):
   self.assertEqual(worker.tick(self.q,100),'GEMINI_VIDEO_ENVIADO')
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'get_file',return_value={'name':'files/file-a','uri':'https://generativelanguage.googleapis.com/files/file-a','state':'ACTIVE'}):
   self.assertEqual(worker.tick(self.q,111),'GEMINI_VIDEO_PRONTO')
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'get_file',return_value={'name':'files/file-a','uri':'https://generativelanguage.googleapis.com/files/file-a','state':'ACTIVE'}),patch.object(api,'generate_content',return_value=self.response()):
   self.assertEqual(worker.tick(self.q,112),'GEMINI_ANALISE_PRONTA')
  row=self.q.db.execute('SELECT state,result_json,input_tokens,output_tokens FROM gemini_work').fetchone()
  self.assertEqual(row['state'],'CLEANUP');self.assertEqual(row['input_tokens'],12000);self.assertEqual(row['output_tokens'],400)
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'delete_file') as delete:
   self.assertEqual(worker.tick(self.q,113),'GEMINI_LIMPEZA');delete.assert_called_once()
  row=self.q.db.execute('SELECT state,result_json FROM gemini_work').fetchone();self.assertEqual(row['state'],'DONE')
  self.assertEqual(json.loads(row['result_json'])['best_title_index'],0)
  self.assertEqual(self.q.db.execute('SELECT state FROM clips').fetchone()[0],'REVIEW')
 def test_crash_with_uncertain_generate_does_not_duplicate_inference(self):
  self.enable()
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'list_files',return_value=[]),patch.object(api,'list_models',return_value={'compatible':True}),patch.object(api,'upload_video',return_value={'file':{'name':'files/file-a','uri':'https://generativelanguage.googleapis.com/files/file-a','state':'PROCESSING'}}):
   worker.tick(self.q,100)
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'get_file',return_value={'name':'files/file-a','uri':'https://generativelanguage.googleapis.com/files/file-a','state':'ACTIVE'}):worker.tick(self.q,111)
  self.q.db.execute("UPDATE gemini_work SET state='GENERATING'");self.q.db.commit()
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'generate_content') as generate:
   self.assertEqual(worker.tick(self.q,112),'GEMINI_RESULTADO_INCERTO');generate.assert_not_called()
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'delete_file') as delete:
   self.assertEqual(worker.tick(self.q,113),'GEMINI_LIMPEZA');delete.assert_called_once()
  self.assertEqual(self.q.db.execute('SELECT state FROM gemini_work').fetchone()[0],'FAILED')
 def test_429_honors_retry_after_without_reupload_or_model_rotation(self):
  self.enable()
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'list_files',return_value=[]),patch.object(api,'list_models',return_value={'compatible':True}),patch.object(api,'upload_video',return_value={'file':{'name':'files/file-a','uri':'https://generativelanguage.googleapis.com/files/file-a','state':'PROCESSING'}}):
   self.assertEqual(worker.tick(self.q,100),'GEMINI_VIDEO_ENVIADO')
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'get_file',return_value={'name':'files/file-a','uri':'https://generativelanguage.googleapis.com/files/file-a','state':'ACTIVE'}):
   self.assertEqual(worker.tick(self.q,111),'GEMINI_VIDEO_PRONTO')
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'get_file',return_value={'name':'files/file-a','uri':'https://generativelanguage.googleapis.com/files/file-a','state':'ACTIVE'}),patch.object(api,'generate_content',side_effect=api.GeminiError('RATE_LIMITED','35')):
   self.assertEqual(worker.tick(self.q,112),'GEMINI_FALLBACK_LOCAL')
  self.assertEqual(self.q.db.execute('SELECT state FROM gemini_work').fetchone()[0],'INFER')
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'generate_content') as generate:
   self.assertEqual(worker.tick(self.q,130),'GEMINI_COTA_PAUSA');generate.assert_not_called()
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'get_file',return_value={'name':'files/file-a','uri':'https://generativelanguage.googleapis.com/files/file-a','state':'ACTIVE'}),patch.object(api,'generate_content',return_value=self.response()):
   self.assertEqual(worker.tick(self.q,148),'GEMINI_ANALISE_PRONTA')
 def test_incompatible_model_fails_closed_before_video_upload(self):
  self.enable()
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'list_files',return_value=[]),patch.object(api,'list_models',return_value={'compatible':False}),patch.object(api,'upload_video') as upload:
   self.assertEqual(worker.tick(self.q,100),'GEMINI_MODELO_INDISPONIVEL')
   upload.assert_not_called()
 def test_deleted_source_cannot_be_uploaded(self):
  self.enable()
  with sqlite3.connect(self.source/'next.sqlite3') as db: db.execute("DELETE FROM clips WHERE id='clip-a'")
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'list_files',return_value=[]),patch.object(api,'upload_video') as upload:
   self.assertEqual(worker.tick(self.q,100),'GEMINI_CLIPE_INDISPONIVEL');upload.assert_not_called()

if __name__=='__main__':unittest.main()
