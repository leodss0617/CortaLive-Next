import contextlib
import json, sqlite3, tempfile, time, unittest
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
  with contextlib.closing(sqlite3.connect(self.source/'next.sqlite3')) as db, db: db.execute('CREATE TABLE clips(id TEXT)');db.execute("INSERT INTO clips VALUES('clip-a')")
 def tearDown(self): self.q.db.close();self.tmp.cleanup()
 def enable(self):
  return api.save_settings({'api_key':'TEST_KEY_NOT_REAL_012345678901234567890','enabled':True,'free_project_confirmed':True,'google_media_consent':True,'model':'gemini-3.5-flash-lite','rpm':5,'tpm':200000,'rpd':50,'quota_confirmed':True},self.home)
 def response(self):
  value={'titles':['Título recomendado número um','Outro título recomendado','Terceira opção contextual'],'best_title_index':0,'caption':'Legenda factual','hashtags':['#Games','#Live','#Clipes','#Reacao','#Momento'],'description':'Resumo factual','quality_score':88,'engagement_score':72,'category':'games','main_subject':'corrida','summary':'Uma corrida aparece.','start_seconds':2,'end_seconds':80,'cut_incomplete':False,'speaker_distinction':'uncertain','evidence':[{'start_seconds':3,'end_seconds':5,'text':'Início da corrida','confidence':0.9},{'start_seconds':77,'end_seconds':79,'text':'Fim da corrida','confidence':0.9}],'continuity_candidate_ids':[],'continuity_confidence':0.0,'continuity_reason':'Sem candidatos enviados'}
  return {'candidates':[{'content':{'parts':[{'text':json.dumps(value,ensure_ascii=False)}]}}],'usageMetadata':{'promptTokenCount':12000,'candidatesTokenCount':400}}
 def test_reconcile_deletes_only_this_install_orphan_files(self):
  worker.init(self.q); ident='a'*32
  with patch.object(api,'instance_id',return_value=ident),patch.object(api,'list_files',return_value=[
    {'name':'files/orphan','displayName':'cortalive-'+ident+'-clip-digest'},
    {'name':'files/live','displayName':'cortalive-'+ident+'-clip-live'},
    {'name':'files/generating','displayName':'cortalive-'+ident+'-clip-generating'},
    {'name':'files/other','displayName':'other-app-upload'}]),patch.object(api,'delete_file') as delete:
   self.q.db.execute("INSERT INTO gemini_work(clip_id,digest,version,state,remote_name,updated) VALUES('clip-a','x',?,'INFER','files/live',1)",(worker.VERSION,))
   self.q.db.execute("INSERT INTO gemini_work(clip_id,digest,version,state,remote_name,updated) VALUES('clip-generating','y',?,'GENERATING','files/generating',1)",(worker.VERSION,));self.q.db.commit()
   worker._reconcile(self.q,self.home,100)
   delete.assert_not_called()
  orphan=self.q.db.execute("SELECT state,remote_name,error_code FROM gemini_work WHERE remote_name='files/orphan'").fetchone()
  self.assertEqual(tuple(orphan),('CLEANUP','files/orphan','ORPHAN_REMOTE_FILE'))
  self.assertIsNone(self.q.db.execute("SELECT 1 FROM gemini_work WHERE remote_name='files/generating' AND state='CLEANUP'").fetchone())
 def test_disabled_is_noop_and_does_not_open_network(self):
  with patch.object(api,'_connection',side_effect=AssertionError('network')): self.assertIsNone(worker.tick(self.q,100))
 def test_staged_upload_inference_cleanup_and_idempotent_result(self):
  self.enable()
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'list_files',return_value=[]),patch.object(api,'list_models',return_value={'compatible':True,'selected_model_available':True}),patch.object(api,'upload_video',return_value={'file':{'name':'files/file-a','uri':'https://generativelanguage.googleapis.com/files/file-a','state':'PROCESSING'}}):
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
 def test_crash_after_remote_upload_recovers_owned_file_without_reupload(self):
  self.enable();worker.init(self.q)
  ident=api.instance_id(self.home)
  display='cortalive-'+ident+'-clip-a-'+self.q.db.execute('SELECT digest FROM clips').fetchone()[0][:12]
  self.q.db.execute("INSERT INTO gemini_meta VALUES('reconciled_at','1000')");self.q.db.commit()
  remote={'name':'files/recovered','displayName':display}
  detail={'name':'files/recovered','uri':'https://generativelanguage.googleapis.com/files/recovered','state':'PROCESSING'}
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'list_files',return_value=[remote]),\
       patch.object(api,'get_file',return_value=detail),patch.object(api,'list_models') as models,\
       patch.object(api,'upload_video') as upload:
   self.assertEqual(worker.tick(self.q,1200),'GEMINI_VIDEO_RECUPERADO')
   models.assert_not_called();upload.assert_not_called()
  row=self.q.db.execute('SELECT state,remote_name FROM gemini_work').fetchone()
  self.assertEqual((row['state'],row['remote_name']),('PROCESSING','files/recovered'))

 def test_crash_with_uncertain_generate_does_not_duplicate_inference(self):
  self.enable()
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'list_files',return_value=[]),patch.object(api,'list_models',return_value={'compatible':True,'selected_model_available':True}),patch.object(api,'upload_video',return_value={'file':{'name':'files/file-a','uri':'https://generativelanguage.googleapis.com/files/file-a','state':'PROCESSING'}}):
   worker.tick(self.q,100)
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'get_file',return_value={'name':'files/file-a','uri':'https://generativelanguage.googleapis.com/files/file-a','state':'ACTIVE'}):worker.tick(self.q,111)
  self.q.db.execute("UPDATE gemini_work SET state='GENERATING'");self.q.db.commit()
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'generate_content') as generate:
   self.assertEqual(worker.tick(self.q,112),'GEMINI_RESULTADO_INCERTO');generate.assert_not_called()
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'delete_file') as delete:
   self.assertEqual(worker.tick(self.q,113),'GEMINI_LIMPEZA');delete.assert_called_once()
  self.assertEqual(self.q.db.execute('SELECT state FROM gemini_work').fetchone()[0],'FAILED')
 def add_pending_clip(self, ident):
  video=self.source/'clips'/(ident+'.mp4');video.write_bytes(b'fake-video-'+ident.encode())
  sha=digest(video)
  self.q.db.execute("INSERT INTO clips(id,filename,digest,score,duration,caption,created,state,source_name) VALUES(?,?,?,90,60,'caption',2,'REVIEW','Streamer')",(ident,video.name,sha))
  with contextlib.closing(sqlite3.connect(self.source/'next.sqlite3')) as db, db:
   db.execute("INSERT INTO clips VALUES(?)",(ident,))
  self.q.db.commit()
  return sha

 def test_failed_recovered_upload_keeps_remote_handle_when_cleanup_is_unauthorized(self):
  self.enable();worker.init(self.q);ident='a'*32
  display='cortalive-'+ident+'-clip-a-'+self.q.db.execute("SELECT digest FROM clips WHERE id='clip-a'").fetchone()[0][:12]
  remote={'name':'files/failed','displayName':display}
  detail={'name':'files/failed','state':'FAILED'}
  def reject(*args,**kwargs):raise api.GeminiError('AUTH_OR_PERMISSION')
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(worker,'_reconcile'),patch.object(api,'instance_id',return_value=ident), \
       patch.object(api,'list_files',return_value=[remote]),patch.object(api,'get_file',return_value=detail), \
       patch.object(api,'delete_file',side_effect=reject),patch.object(api,'upload_video') as upload:
   self.assertEqual(worker.tick(self.q,100),'GEMINI_VIDEO_FALHOU')
   row=self.q.db.execute("SELECT state,remote_name,error_code,attempts FROM gemini_work WHERE clip_id='clip-a'").fetchone()
   self.assertEqual(tuple(row),('CLEANUP','files/failed','FILE_PROCESSING_FAILED',0))
   self.assertEqual(worker.tick(self.q,101),'GEMINI_LIMPEZA_PENDENTE')
  self.assertIsNone(self.q.db.execute("SELECT value FROM gemini_meta WHERE key='auth_blocked_until'").fetchone())
  row=self.q.db.execute("SELECT state,remote_name,error_code,attempts FROM gemini_work WHERE clip_id='clip-a'").fetchone()
  self.assertEqual(tuple(row),('CLEANUP','files/failed','FILE_PROCESSING_FAILED',1))
  upload.assert_not_called()

 def test_cleanup_failure_is_backed_off_without_blocking_next_clip(self):
  self.enable();worker.init(self.q);self.add_pending_clip('clip-b')
  sha=self.q.db.execute("SELECT digest FROM clips WHERE id='clip-a'").fetchone()[0]
  self.q.db.execute("INSERT INTO gemini_work(clip_id,digest,version,state,remote_name,attempts,updated,error_code) VALUES('clip-a',?,?,'CLEANUP','files/stuck',0,1,'REMOTE_ERROR')",(sha,worker.VERSION));self.q.db.commit()
  def reject(*args,**kwargs):raise api.GeminiError('REMOTE_ERROR')
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(worker,'_reconcile'),patch.object(api,'delete_file',side_effect=reject),patch.object(api,'list_files',return_value=[]),patch.object(api,'list_models',return_value={'selected_model_available':True}),patch.object(api,'upload_video',return_value={'file':{'name':'files/next','uri':'https://example.invalid/next','state':'PROCESSING'}}) as upload:
   self.assertEqual(worker.tick(self.q,100),'GEMINI_VIDEO_ENVIADO')
  cleanup=self.q.db.execute("SELECT state,remote_name,attempts,retry_at FROM gemini_work WHERE clip_id='clip-a'").fetchone()
  self.assertEqual((cleanup['state'],cleanup['remote_name'],cleanup['attempts']),('CLEANUP','files/stuck',1))
  self.assertGreater(cleanup['retry_at'],100)
  upload.assert_called_once()

 def test_cleanup_auth_failure_isolated_and_next_clip_can_upload(self):
  self.enable();worker.init(self.q);self.add_pending_clip('clip-b')
  sha=self.q.db.execute("SELECT digest FROM clips WHERE id='clip-a'").fetchone()[0]
  self.q.db.execute("INSERT INTO gemini_work(clip_id,digest,version,state,remote_name,updated,error_code) VALUES('clip-a',?,?,'CLEANUP','files/stuck',1,'REMOTE_ERROR')",(sha,worker.VERSION));self.q.db.commit()
  def reject(*args,**kwargs):raise api.GeminiError('AUTH_OR_PERMISSION')
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(worker,'_reconcile'),patch.object(api,'delete_file',side_effect=reject),patch.object(api,'list_files',return_value=[]),patch.object(api,'list_models',return_value={'selected_model_available':True}),patch.object(api,'upload_video',return_value={'file':{'name':'files/next','uri':'https://example.invalid/next','state':'PROCESSING'}}) as upload:
   self.assertEqual(worker.tick(self.q,100),'GEMINI_VIDEO_ENVIADO')
  cleanup=self.q.db.execute("SELECT state,remote_name,attempts,retry_at FROM gemini_work WHERE clip_id='clip-a'").fetchone()
  self.assertEqual((cleanup['state'],cleanup['remote_name'],cleanup['attempts']),('CLEANUP','files/stuck',1))
  self.assertGreater(cleanup['retry_at'],100)
  self.assertIsNone(self.q.db.execute("SELECT value FROM gemini_meta WHERE key='auth_blocked_until'").fetchone())
  upload.assert_called_once()
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(worker,'_reconcile'),patch.object(api,'delete_file') as delete,patch.object(api,'get_file',return_value={'name':'files/next','uri':'https://example.invalid/next','state':'PROCESSING'}):
   self.assertEqual(worker.tick(self.q,111),'GEMINI_AGUARDANDO_VIDEO')
  delete.assert_not_called()

 def test_pending_remote_file_cap_blocks_additional_uploads(self):
  self.enable();worker.init(self.q)
  for i in range(10):
   ident='remote-'+str(i);sha='digest-'+str(i);state='CLEANUP' if i<5 else 'PROCESSING'
   self.q.db.execute("INSERT INTO gemini_work(clip_id,digest,version,state,remote_name,retry_at,updated) VALUES(?,?,?,?,?,?,1)",(ident,sha,worker.VERSION,state,'files/'+ident,200))
  self.q.db.commit()
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(worker,'_reconcile'),patch.object(api,'upload_video') as upload:
   self.assertEqual(worker.tick(self.q,100),'GEMINI_LIMPEZA_LIMITE')
  upload.assert_not_called()

 def test_retry_after_is_not_shortened_to_one_hour(self):
  self.assertEqual(worker._retry_delay('7200',1),7200)
  import email.utils
  prescribed=email.utils.formatdate(time.time()+7200,usegmt=True)
  self.assertGreaterEqual(worker._retry_delay(prescribed,1),7198)

 def test_429_honors_retry_after_without_reupload_or_model_rotation(self):
  self.enable()
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'list_files',return_value=[]),patch.object(api,'list_models',return_value={'compatible':True,'selected_model_available':True}),patch.object(api,'upload_video',return_value={'file':{'name':'files/file-a','uri':'https://generativelanguage.googleapis.com/files/file-a','state':'PROCESSING'}}):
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
 def test_pause_after_upload_finalization_deletes_remote_file(self):
  from datetime import timezone
  self.enable();worker.init(self.q)
  with contextlib.closing(sqlite3.connect(self.source/'next.sqlite3')) as db, db:db.execute("INSERT INTO clips VALUES('clip-a')")
  def upload(*args,**kwargs):
   kwargs['check']()
   (self.home/'context.stop').touch()
   return {'file':{'name':'files/finalized','uri':'https://generativelanguage.googleapis.com/files/finalized','state':'PROCESSING'}}
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'list_files',return_value=[]), \
       patch.object(api,'list_models',return_value={'compatible':True,'selected_model_available':True}),patch.object(api,'upload_video',side_effect=upload), \
       patch.object(api,'delete_file') as delete:
   self.assertEqual(worker.tick(self.q,100),'GEMINI_PAUSADO')
  delete.assert_called_once_with('files/finalized',self.home)
  self.assertEqual(self.q.db.execute('SELECT state FROM gemini_work').fetchone()[0],'PENDING')

 def test_technical_failure_keeps_original_clip_and_deduplicates_retry(self):
  self.enable();calls=[]
  def fail_upload(*args,**kwargs):
   calls.append(args[0]);raise api.GeminiError('NETWORK_ERROR')
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'list_files',return_value=[]),\
       patch.object(api,'list_models',return_value={'compatible':True,'selected_model_available':True}),patch.object(api,'upload_video',side_effect=fail_upload):
   self.assertEqual(worker.tick(self.q,100),'GEMINI_FALLBACK_LOCAL')
  self.assertEqual(self.q.db.execute('SELECT state FROM clips').fetchone()[0],'REVIEW')
  self.assertEqual(self.q.db.execute('SELECT state FROM gemini_work').fetchone()[0],'RETRY_WAIT')
  self.assertTrue(self.video.is_file())
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'upload_video',side_effect=fail_upload):
   self.assertEqual(worker.tick(self.q,101),'GEMINI_SEM_PENDENCIAS')
  self.assertEqual(len(calls),1)

 def test_prompt_anchors_distinct_titles_to_observed_evidence(self):
  prompt=worker.PROMPT.casefold()
  self.assertIn('três títulos contextuais distintos',prompt)
  self.assertIn('cada um ancorado nas evidências observáveis',prompt)
  self.assertIn('não acrescente fatos ausentes das evidências',prompt)

 def test_stage_events_record_upload_processing_generation_and_cleanup(self):
  self.enable();_model=api.DEFAULT_MODEL
  def listed(*args,**kwargs):return {'compatible':True,'selected_model_available':True}
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'list_files',return_value=[]),patch.object(api,'list_models',side_effect=listed),patch.object(api,'upload_video',return_value={'file':{'name':'files/event','uri':'https://example.invalid/file','state':'PROCESSING'}}):
   self.assertEqual(worker.tick(self.q,100),'GEMINI_VIDEO_ENVIADO')
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'get_file',return_value={'name':'files/event','uri':'https://example.invalid/file','state':'ACTIVE'}):
   self.assertEqual(worker.tick(self.q,111),'GEMINI_VIDEO_PRONTO')
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'get_file',return_value={'name':'files/event','uri':'https://example.invalid/file','state':'ACTIVE'}),patch.object(api,'generate_content',return_value=self.response()):
   self.assertEqual(worker.tick(self.q,112),'GEMINI_ANALISE_PRONTA')
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'delete_file'):
   self.assertEqual(worker.tick(self.q,113),'GEMINI_LIMPEZA')
  rows=self.q.db.execute('SELECT stage,state,model,started_at,finished_at,duration_ms,error_code FROM gemini_events ORDER BY id').fetchall()
  self.assertTrue({'UPLOAD','FILE_PROCESSING','GENERATION','CLEANUP'}<={r['stage'] for r in rows})
  self.assertTrue(all(r['state']=='DONE' for r in rows))
  self.assertTrue(all(r['model']==_model for r in rows))
  self.assertTrue(all(r['started_at'] is not None and r['finished_at'] is not None and r['duration_ms']>=0 for r in rows))
  serialized=json.dumps([dict(r) for r in rows])
  self.assertNotIn('TEST_KEY',serialized);self.assertNotIn('example.invalid',serialized)

 def test_invalid_structured_result_retries_after_cleanup_with_limit(self):
  self.enable()
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'list_files',return_value=[]),patch.object(api,'list_models',return_value={'compatible':True,'selected_model_available':True}),patch.object(api,'upload_video',return_value={'file':{'name':'files/retry','uri':'https://example.invalid/file','state':'PROCESSING'}}):
   worker.tick(self.q,100)
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'get_file',return_value={'name':'files/retry','uri':'https://example.invalid/file','state':'ACTIVE'}):
   worker.tick(self.q,111)
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'get_file',return_value={'name':'files/retry','uri':'https://example.invalid/file','state':'ACTIVE'}),patch.object(api,'generate_content',return_value={'candidates':[]}):
   self.assertEqual(worker.tick(self.q,112),'GEMINI_RESPOSTA_INVALIDA')
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'delete_file'):
   worker.tick(self.q,113)
  row=self.q.db.execute('SELECT state,attempts,retry_at,error_code FROM gemini_work').fetchone()
  self.assertEqual((row['state'],row['attempts'],row['error_code']),('RETRY_WAIT',1,'INVALID_STRUCTURED_RESULT'))
  self.assertGreater(row['retry_at'],113)
  event=self.q.db.execute("SELECT state,error_code FROM gemini_events WHERE stage='GENERATION'").fetchone()
  self.assertEqual(tuple(event),('FAILED','INVALID_STRUCTURED_RESULT'))

 def test_network_upload_retry_is_bounded(self):
  self.enable();calls=[]
  def fail(*args,**kwargs):calls.append(1);raise api.GeminiError('NETWORK_ERROR')
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'list_files',return_value=[]),patch.object(api,'list_models',return_value={'compatible':True,'selected_model_available':True}),patch.object(api,'upload_video',side_effect=fail):
   self.assertEqual(worker.tick(self.q,100),'GEMINI_FALLBACK_LOCAL')
   self.assertEqual(worker.tick(self.q,101),'GEMINI_SEM_PENDENCIAS')
   for now in (200,300):
    self.q.db.execute('UPDATE gemini_work SET retry_at=0');self.q.db.commit()
    self.assertEqual(worker.tick(self.q,now),'GEMINI_FALLBACK_LOCAL')
   self.q.db.execute('UPDATE gemini_work SET retry_at=0');self.q.db.commit()
   self.assertEqual(worker.tick(self.q,400),'GEMINI_SEM_PENDENCIAS')
  row=self.q.db.execute('SELECT state,attempts FROM gemini_work').fetchone()
  self.assertEqual((row['state'],row['attempts']),('FAILED',3))
  self.assertEqual(len(calls),3)

 def test_running_stage_event_is_interrupted_after_restart(self):
  worker.init(self.q)
  clip=self.q.db.execute("SELECT id,digest FROM clips WHERE id='clip-a'").fetchone()
  self.q.db.execute("INSERT INTO gemini_events(clip_id,digest,version,attempt,stage,model,state,started_at,duration_ms) VALUES(?,?,?,1,'GENERATION',?,'RUNNING',100,4000)",
      (clip['id'],clip['digest'],worker.VERSION,api.DEFAULT_MODEL));self.q.db.commit()
  worker._EVENT_MONOTONIC.clear();worker.init(self.q)
  row=self.q.db.execute('SELECT state,error_code,duration_ms FROM gemini_events').fetchone()
  self.assertEqual(tuple(row),('INTERRUPTED','WORKER_RESTARTED',4000))

 def test_prompt_anchors_distinct_titles_to_observed_evidence(self):
  prompt=worker.PROMPT.casefold()
  self.assertIn('três títulos contextuais distintos',prompt)
  self.assertIn('cada um ancorado nas evidências observáveis',prompt)
  self.assertIn('não acrescente fatos ausentes das evidências',prompt)

 def test_legacy_model_never_reaches_generation_or_upload(self):
  self.enable();cfg=api._read_secret(self.home);cfg.update(model='gemini-2.5-flash-lite',enabled=True)
  api.secret_path(self.home).write_text(json.dumps(cfg));api.secret_path(self.home).chmod(0o600)
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'list_files') as files,patch.object(api,'list_models') as models,patch.object(api,'upload_video') as upload:
   self.assertEqual(worker.tick(self.q,100),'GEMINI_MODELO_LEGADO_DESATIVADO')
   files.assert_not_called();models.assert_not_called();upload.assert_not_called()

 def test_unknown_model_quota_blocks_before_upload(self):
  self.enable();cfg=api._read_secret(self.home)
  ref=api.project_ref(cfg['api_key']);cfg.update(model='gemini-3.5-flash-lite',enabled=True,rpm=None,tpm=None,rpd=None,source='user_entered')
  cfg['quota_by_project_model'][ref]['gemini-3.5-flash-lite']={'rpm':None,'tpm':None,'rpd':None,'source':'user_entered'}
  api.secret_path(self.home).write_text(json.dumps(cfg));api.secret_path(self.home).chmod(0o600)
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'list_files') as files,patch.object(api,'list_models') as models,patch.object(api,'upload_video') as upload:
   self.assertEqual(worker.tick(self.q,100),'GEMINI_COTA_NAO_CONFIRMADA')
   files.assert_not_called();models.assert_not_called();upload.assert_not_called()

 def test_generate_content_model_404_cleans_handle_once_without_retry_loop(self):
  self.enable();worker.init(self.q)
  upload={'file':{'name':'files/file-a','uri':'https://generativelanguage.googleapis.com/files/file-a','state':'PROCESSING'}}
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'list_files',return_value=[]),patch.object(api,'list_models',return_value={'compatible':True,'selected_model_available':True}),patch.object(api,'upload_video',return_value=upload):
   self.assertEqual(worker.tick(self.q,100),'GEMINI_VIDEO_ENVIADO')
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'get_file',return_value={'name':'files/file-a','uri':upload['file']['uri'],'state':'ACTIVE'}):
   self.assertEqual(worker.tick(self.q,111),'GEMINI_VIDEO_PRONTO')
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'get_file',return_value={'name':'files/file-a','uri':upload['file']['uri'],'state':'ACTIVE'}),patch.object(api,'generate_content',side_effect=api.GeminiError('GENERATION_RESOURCE_NOT_FOUND',reason='MODEL_NOT_FOUND')):
   self.assertEqual(worker.tick(self.q,112),'GEMINI_FALLBACK_LOCAL')
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'delete_file',return_value=None):
   self.assertEqual(worker.tick(self.q,113),'GEMINI_LIMPEZA')
  row=self.q.db.execute('SELECT state,error_code,attempts,remote_name FROM gemini_work').fetchone()
  self.assertEqual(tuple(row),('FAILED','MODEL_NOT_FOUND',1,''))
  self.assertEqual(self.q.db.execute('SELECT COUNT(*) FROM gemini_requests').fetchone()[0],1)
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'upload_video') as upload_retry:
   self.assertEqual(worker.tick(self.q,1000),'GEMINI_SEM_PENDENCIAS')
   upload_retry.assert_not_called()

 def test_incompatible_model_fails_closed_before_video_upload(self):
  self.enable()
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'list_files',return_value=[]),patch.object(api,'list_models',return_value={'compatible':True,'selected_model_available':False}),patch.object(api,'upload_video') as upload:
   self.assertEqual(worker.tick(self.q,100),'GEMINI_MODELO_INDISPONIVEL')
   upload.assert_not_called()
 def test_rpm_tpm_and_rpd_reservations_block_before_inference(self):
  worker.init(self.q)
  row=self.q.db.execute("SELECT * FROM clips WHERE id='clip-a'").fetchone()
  cfg={'model':'gemini-3.5-flash-lite','rpm':1,'tpm':100000,'rpd':50,'source':'ai_studio_confirmed'}
  with patch.object(worker,'PACIFIC',timezone.utc):
   self.assertTrue(worker._reserve(self.q,row,cfg,1000))
   self.assertFalse(worker._reserve(self.q,row,cfg,1001))
  self.q.db.execute('DELETE FROM gemini_requests');self.q.db.commit()
  cfg['rpm']=5;cfg['tpm']=1000
  self.q.db.execute("INSERT INTO gemini_requests(at,model,estimate,clip_id) VALUES(?,?,?,?)",(990,cfg['model'],1000,'other'))
  self.q.db.commit()
  with patch.object(worker,'PACIFIC',timezone.utc):self.assertFalse(worker._reserve(self.q,row,cfg,1000))
  self.q.db.execute('DELETE FROM gemini_requests');self.q.db.commit()
  cfg['tpm']=100000;cfg['rpd']=1
  self.q.db.execute("INSERT INTO gemini_requests(at,model,estimate,clip_id) VALUES(?,?,?,?)",(900,cfg['model'],1000,'other'))
  self.q.db.commit()
  with patch.object(worker,'PACIFIC',timezone.utc):self.assertFalse(worker._reserve(self.q,row,cfg,1000))

 def test_deleted_source_cannot_be_uploaded(self):
  self.enable()
  with contextlib.closing(sqlite3.connect(self.source/'next.sqlite3')) as db, db: db.execute("DELETE FROM clips WHERE id='clip-a'")
  with patch.object(worker,'PACIFIC',timezone.utc),patch.object(api,'list_files',return_value=[]),patch.object(api,'upload_video') as upload:
   self.assertEqual(worker.tick(self.q,100),'GEMINI_CLIPE_INDISPONIVEL');upload.assert_not_called()


 def test_sequence_candidates_are_limited_to_same_stream_session_time_and_context(self):
  with contextlib.closing(sqlite3.connect(self.source/'next.sqlite3')) as db, db:
   db.execute('DROP TABLE clips')
   db.execute('''CREATE TABLE clips(id TEXT,job_id TEXT,source_name TEXT,source_platform TEXT,
      source_stream_id TEXT,source_channel_id TEXT,sequence_connection TEXT,sequence_start REAL,
      duration REAL,created REAL,title TEXT,transcript TEXT)''')
   rows=[
    ('clip-a','job-a','Streamer','kick','stream-a','channel-a','conn-a',0,90,1,'Resgate do cachorro perdido','Resgate do cachorro perdido na floresta, encontramos pegadas perto da ponte.'),
    ('clip-b','job-a','Streamer','kick','stream-a','channel-a','conn-a',90,90,2,'Resgate do cachorro perdido','Resgate do cachorro perdido seguimos pegadas pela ponte na floresta.'),
    ('clip-other-streamer','job-a','OutraPessoa','kick','stream-a','channel-a','conn-a',180,90,3,'Resgate do cachorro perdido','Resgate do cachorro perdido seguimos pegadas pela ponte na floresta.'),
    ('clip-other-topic','job-a','Streamer','kick','stream-a','channel-a','conn-a',180,90,4,'Receita de bolo chocolate','Misture farinha açúcar chocolate manteiga ovos e asse no forno.')]
   db.executemany('INSERT INTO clips VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',rows)
  self.assertEqual(worker._candidate_ids(self.q,{'id':'clip-a'}),['clip-b'])

 def test_sequence_candidates_include_unmatched_continuation_suggestions(self):
  with contextlib.closing(sqlite3.connect(self.source/'next.sqlite3')) as db, db:
   db.execute('DROP TABLE clips')
   db.execute('''CREATE TABLE clips(id TEXT,job_id TEXT,source_name TEXT,source_platform TEXT,
      source_stream_id TEXT,source_channel_id TEXT,sequence_connection TEXT,sequence_start REAL,
      duration REAL,created REAL,title TEXT,transcript TEXT)''')
   rows=[
    ('clip-a','job-a','Streamer','kick','stream-a','channel-a','conn-a',0,90,1,'Resgate do cachorro perdido','Resgate do cachorro perdido na floresta, encontramos pegadas perto da ponte.'),
    ('clip-next','job-a','Streamer','kick','stream-a','channel-a','conn-a',140,90,2,'Resgate do cachorro perdido','Resgate do cachorro perdido seguimos pegadas pela ponte na floresta.'),
    ('clip-final','job-a','Streamer','kick','stream-a','channel-a','conn-a',500,90,3,'Resgate do cachorro perdido','Resgate do cachorro perdido seguimos pegadas pela ponte na floresta.')]
   db.executemany('INSERT INTO clips VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',rows)
  self.assertEqual(worker._candidate_ids(self.q,{'id':'clip-a'}),['clip-next'])

 def test_pacific_timezone_uses_termux_iana_file_and_fails_closed(self):
  from zoneinfo import ZoneInfoNotFoundError
  class FakeZoneInfo:
   def __call__(self,key): raise ZoneInfoNotFoundError(key)
   def from_file(self,stream,key):
    self.opened=(stream.read(),key)
    return self.opened
  prefix=self.home/'termux';zone=prefix/'share/zoneinfo/America/Los_Angeles'
  zone.parent.mkdir(parents=True);zone.write_bytes(b'iana-tzif-fixture')
  factory=FakeZoneInfo()
  self.assertEqual(worker.load_pacific(factory,prefix), (b'iana-tzif-fixture','America/Los_Angeles'))
  self.assertIsNone(worker.load_pacific(factory,self.home/'missing-prefix'))

 def test_installed_iana_timezone_applies_both_dst_transitions(self):
  from datetime import datetime,timezone
  zone=worker.load_pacific()
  if zone is None:self.skipTest('IANA database is not installed in this environment')
  march_before=datetime(2026,3,8,9,59,tzinfo=timezone.utc).astimezone(zone)
  march_after=datetime(2026,3,8,10,tzinfo=timezone.utc).astimezone(zone)
  november_before=datetime(2026,11,1,8,59,tzinfo=timezone.utc).astimezone(zone)
  november_after=datetime(2026,11,1,9,tzinfo=timezone.utc).astimezone(zone)
  self.assertEqual(march_before.utcoffset().total_seconds(),-8*3600)
  self.assertEqual(march_after.utcoffset().total_seconds(),-7*3600)
  self.assertEqual(november_before.utcoffset().total_seconds(),-7*3600)
  self.assertEqual(november_after.utcoffset().total_seconds(),-8*3600)
  spring_start=worker._today_start(datetime(2026,3,8,12,tzinfo=timezone.utc).timestamp())
  spring_next=worker._today_start(datetime(2026,3,9,12,tzinfo=timezone.utc).timestamp())
  fall_start=worker._today_start(datetime(2026,11,1,12,tzinfo=timezone.utc).timestamp())
  fall_next=worker._today_start(datetime(2026,11,2,12,tzinfo=timezone.utc).timestamp())
  self.assertEqual(spring_next-spring_start,23*3600)
  self.assertEqual(fall_next-fall_start,25*3600)

if __name__=='__main__':unittest.main()
