import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from publisher_local.queue_local import Queue
from publisher_local import ui_api

class PublicationUITests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.home=Path(self.tmp.name)/'queue'
        self.source=Path(self.tmp.name)/'source'
        (self.source/'clips').mkdir(parents=True)
        self.q=Queue(self.home,self.source)
        db=sqlite3.connect(self.source/'next.sqlite3')
        db.execute('CREATE TABLE clips(id TEXT,filename TEXT,title TEXT,score REAL,duration REAL,created REAL,source_name TEXT)')
        self.ident='a'*32
        (self.source/'clips'/'video.mp4').write_bytes(b'test media')
        db.execute('INSERT INTO clips VALUES(?,?,?,?,?,?,?)',(self.ident,'video.mp4','Titulo',95,90,time.time()+1,'origem'))
        db.commit();db.close()
        self.q.scan();self.q.db.close()
        self.opts={'account':'target','username':'clipesd.s.s','can_post':True,'privacy':['PUBLIC_TO_EVERYONE'],'duration_max':600,'interactions':{'allow_comment':True,'allow_duet':False,'allow_stitch':False},'noncommercial':True}
        self.body={'account':'target','caption':'Legenda','privacy':'PUBLIC_TO_EVERYONE','reviewed':True,'rights':True,'consent':True,'noncommercial':True,'music_confirmed':True,'allow_comment':True,'allow_duet':False,'allow_stitch':False}
        self.patches=[patch.object(ui_api,'HOME',self.home),patch.object(ui_api,'Queue',side_effect=lambda:Queue(self.home,self.source)),patch.object(ui_api,'options',return_value=self.opts)]
        for p in self.patches:p.start()
    def finish_audio(self,state='MANUAL',sha=None):
        q=Queue(self.home,self.source)
        try:
            q.db.execute('CREATE TABLE IF NOT EXISTS context_work(clip_id TEXT PRIMARY KEY,digest TEXT,state TEXT,attempts INTEGER,retry_at REAL,updated REAL)')
            if sha is None:sha=q.db.execute('SELECT digest FROM clips WHERE id=?',(self.ident,)).fetchone()[0]
            q.db.execute('INSERT OR REPLACE INTO context_work VALUES(?,?,?,?,?,?)',(self.ident,sha,state,0,0,0))
            q.db.commit()
        finally:q.db.close()
    def tearDown(self):
        for p in reversed(self.patches):p.stop()
        self.tmp.cleanup()
    def test_gallery_context_title_read_only_and_manual_priority(self):
        q=Queue(self.home,self.source)
        try:
            row=q.db.execute('SELECT * FROM clips').fetchone()
            q.db.execute('CREATE TABLE IF NOT EXISTS publication_transcripts(clip_id TEXT PRIMARY KEY,digest TEXT NOT NULL,text TEXT NOT NULL)')
            q.db.execute('INSERT INTO publication_transcripts VALUES(?,?,?)',(self.ident,row['digest'],'Pra eu ter vendido uns outros expórios, mas não tem problema consigo pegar alguns e liberar aquele carro.'))
            q.db.commit()
            generic=dict(id=self.ident,title='origem · Trecho da transmissão',source_name='origem')
            with patch.object(ui_api,'SOURCE',self.source):
                titles=ui_api.gallery_titles(self.source,[generic])
                self.assertIn('liberar aquele carro',titles[self.ident].lower())
                self.assertEqual(ui_api.gallery_titles(self.source,[dict(generic,title='Meu título manual')]),{})
                self.assertEqual(ui_api.gallery_titles(self.source,[dict(generic,series_title='História — Parte 1')]),{})
                self.assertEqual(q.db.execute('SELECT caption FROM clips').fetchone()[0],row['caption'])
        finally:q.db.close()
    def test_refined_audio_fallback_in_gallery_and_review(self):
        from publisher_local.refine_audio import init
        self.finish_audio()
        q=Queue(self.home,self.source)
        try:
            row=q.db.execute('SELECT * FROM clips').fetchone()
            q.db.execute('CREATE TABLE IF NOT EXISTS publication_transcripts(clip_id TEXT PRIMARY KEY,digest TEXT NOT NULL,text TEXT NOT NULL)')
            old='Uma conversa bastante complicada ocorreu durante aquele momento.'
            new='Tem uma outra fazenda aqui que dá pra explorar, frog war.'
            q.db.execute('INSERT OR REPLACE INTO publication_transcripts VALUES(?,?,?)',(self.ident,row['digest'],old))
            init(q)
            q.db.execute('INSERT INTO audio_refinement VALUES(?,?,?,?,?,?)',(self.ident,row['digest'],old,new,'READY',0))
            q.db.commit()
            generic=dict(id=self.ident,title='origem · Trecho da transmissão',source_name='origem')
            with patch.object(ui_api,'SOURCE',self.source):
                self.assertEqual(ui_api.gallery_titles(self.source,[generic])[self.ident],'Explorar outra fazenda?')
            self.assertTrue(ui_api.listing()['clips'][0]['caption'].startswith('Explorar outra fazenda?'))
            self.assertEqual(q.db.execute('SELECT text FROM publication_transcripts').fetchone()[0],old)
        finally:q.db.close()
    def test_series_review_does_not_rewrite_authorized_payload(self):
        self.finish_audio()
        with patch('core.clip_series.read_history',return_value=[{'clips':[{'id':self.ident,'series_title':'História — Parte 2'}]}]):
            row=ui_api.listing()['clips'][0]
            self.assertEqual(row['series_title'],'História — Parte 2')
            self.assertTrue(row['caption'].startswith('História — Parte 2'))
            ui_api.enqueue(self.ident,dict(self.body,caption='Minha edição — Parte 2'))
            row=ui_api.listing()['clips'][0]
            self.assertEqual(row['state'],'QUEUED')
            self.assertNotIn('series_title',row)
            self.assertEqual(row['caption'],'Minha edição — Parte 2')
            q=Queue(self.home,self.source)
            try:
                payload=json.loads(q.db.execute('SELECT payload FROM zernio_submissions').fetchone()[0])
                self.assertEqual(payload['caption'],'Minha edição — Parte 2')
            finally:q.db.close()
    def test_visual_caption_only_matching_digest_and_complete(self):
        from publisher_local import visual_context as v
        self.finish_audio('RUNNING')
        q=Queue(self.home,self.source)
        try:
            q.db.execute("UPDATE clips SET source_name='gabepeixe'")
            q.db.commit()
            row=q.db.execute('SELECT * FROM clips').fetchone()
            v.init_visual(q)
            v.save_visual(q,row,'DONE',False,{'title':'Um convite para o grupo? 👀','tag':'#Grupo','evidence':'mas me querem no grupo'})
            item=ui_api.listing()['clips'][0]
            self.assertEqual(item['context'],'visual')
            self.assertFalse(item['audio_ready'])
            with self.assertRaises(ValueError):ui_api.enqueue(self.ident,self.body)
            self.finish_audio('DONE')
            item=ui_api.listing()['clips'][0]
            self.assertTrue(item['audio_ready'])
            self.assertIn('#loud',item['caption'])
            self.assertIn('#gta6',item['caption'])
            self.assertIn('#Grupo',item['caption'])
            q.db.execute("UPDATE context_visual SET digest='old'")
            q.db.commit()
            self.assertNotEqual(ui_api.listing()['clips'][0]['context'],'visual')
        finally:q.db.close()
    def test_gemini_best_metadata_is_default_only_above_both_quality_gates(self):
        from publisher_local.gemini_worker import VERSION
        q=Queue(self.home,self.source)
        try:
            clip=q.db.execute('SELECT * FROM clips').fetchone()
            q.db.execute('''CREATE TABLE gemini_work(clip_id TEXT,digest TEXT,version TEXT,state TEXT,
                remote_name TEXT DEFAULT '',retry_at REAL DEFAULT 0,attempts INTEGER DEFAULT 0,updated REAL DEFAULT 0,
                result_json TEXT DEFAULT '',error_code TEXT DEFAULT '',input_tokens INTEGER,output_tokens INTEGER,estimated_tokens INTEGER,
                PRIMARY KEY(clip_id,digest,version))''')
            result={'titles':['Título recomendado número um','Alternativa contextual','Terceiro título bom'],
              'best_title_index':0,'caption':'Legenda factual','hashtags':['#Games','#Live','#Clipes','#Reacao','#Momento'],
              'quality_score':85,'start_seconds':2,'end_seconds':60,
              'evidence':[{'start_seconds':10,'end_seconds':14,'text':'Evidência visível','confidence':0.9}]}
            q.db.execute("INSERT INTO gemini_work(clip_id,digest,version,state,result_json) VALUES(?,?,?,'DONE',?)",
                (self.ident,clip['digest'],VERSION,json.dumps(result)))
            q.db.commit()
            with patch.object(ui_api,'context_map',return_value={self.ident:{'context':'missing','caption':'','excerpt':''}}):
                item=ui_api.listing()['clips'][0]
            self.assertEqual(item['context'],'gemini')
            self.assertTrue(item['audio_ready'])
            self.assertTrue(item['caption'].startswith('Título recomendado número um\nLegenda factual'))
            ui_api.enqueue(self.ident,self.body)
            saved=json.loads(q.db.execute('SELECT payload FROM zernio_submissions').fetchone()[0])
            self.assertEqual(saved['caption'],self.body['caption'])
        finally:q.db.close()

    def test_stale_gemini_result_cannot_supply_caption_or_review_gate(self):
        from publisher_local.gemini_worker import VERSION
        q=Queue(self.home,self.source)
        try:
            q.db.execute('''CREATE TABLE gemini_work(clip_id TEXT,digest TEXT,version TEXT,state TEXT,
                remote_name TEXT DEFAULT '',retry_at REAL DEFAULT 0,attempts INTEGER DEFAULT 0,updated REAL DEFAULT 0,
                result_json TEXT DEFAULT '',error_code TEXT DEFAULT '',input_tokens INTEGER,output_tokens INTEGER,estimated_tokens INTEGER,
                PRIMARY KEY(clip_id,digest,version))''')
            stale={'titles':['Título recomendado número um','Alternativa contextual','Terceiro título bom'],
              'best_title_index':0,'caption':'Legenda antiga','hashtags':['#Games','#Live','#Clipes','#Reacao','#Momento'],
              'quality_score':99,'start_seconds':2,'end_seconds':60,
              'evidence':[{'start_seconds':10,'end_seconds':14,'text':'Evidência antiga','confidence':0.99}]}
            q.db.execute("INSERT INTO gemini_work(clip_id,digest,version,state,result_json) VALUES(?, 'old-digest', ?,'DONE',?)",
                (self.ident,VERSION,json.dumps(stale)))
            q.db.commit()
            with patch.object(ui_api,'context_map',return_value={self.ident:{'context':'missing','caption':'','excerpt':''}}):
                item=ui_api.listing()['clips'][0]
            self.assertNotEqual(item['context'],'gemini')
            self.assertFalse(item['audio_ready'])
            self.assertNotIn('Título recomendado número um',item['caption'])
        finally:q.db.close()

    def test_gemini_dashboard_reports_timezone_and_local_usage_without_credentials(self):
        status=ui_api.gemini_status()
        self.assertIn('timezone_ready',status)
        self.assertIn('rpm_used',status['usage_window'])
        self.assertIn('tpm_reserved',status['usage_window'])
        self.assertIn('rpd_used',status['usage_window'])
        if not status['timezone_ready']:
            self.assertEqual(status['timezone_install'],'python -m pip install tzdata')
        self.assertNotIn('api_key',status)
        self.assertNotIn('TEST_KEY',json.dumps(status))

    def test_short_speech_and_grounded_topics(self):
        title,evidence=ui_api.short_context_caption('gabepeixe','Essa corrida parece muito complicada!')
        self.assertEqual(title.splitlines()[0],'Essa corrida parece muito complicada!')
        self.assertIn('#Corrida',title)
        self.assertEqual(evidence,'Essa corrida parece muito complicada!')
        self.assertIsNone(ui_api.short_context_caption('gabepeixe','Descepcionado total vian.'))
        self.assertIsNone(ui_api.short_context_caption('gabepeixe','[Música]'))
        self.assertIsNone(ui_api.short_context_caption('gabepeixe','Vamos cheirar, '*20))
    def test_missing_audio_is_not_context_ready(self):
        self.finish_audio('MANUAL')
        with sqlite3.connect(self.source/'next.sqlite3') as db:
            db.execute("UPDATE clips SET title='Trecho da transmissão'")
        row=ui_api.listing()['clips'][0]
        self.assertEqual(row['analysis_state'],'MANUAL')
        self.assertEqual(row['analysis_percent'],100)
        self.assertEqual(row['context'],'missing')
    def test_contextual_caption_only_for_unapproved_matching_clip(self):
        q=Queue(self.home,self.source)
        q.db.execute('CREATE TABLE IF NOT EXISTS publication_transcripts(clip_id TEXT PRIMARY KEY,digest TEXT NOT NULL,text TEXT NOT NULL)')
        sha=q.db.execute('SELECT digest FROM clips WHERE id=?',(self.ident,)).fetchone()[0]
        q.db.execute('INSERT INTO publication_transcripts VALUES(?,?,?)',(self.ident,sha,'Pra eu ter vendido uns outros expórios, mas não tem problema consigo pegar alguns e liberar aquele carro.'))
        q.db.commit()
        try:
            row=ui_api.listing()['clips'][0]
            self.assertEqual(row['context'],'conservative')
            self.assertIn('liberar aquele carro',row['caption'].lower())
            self.assertIn('#Carros',row['caption'])
            self.assertEqual(len(row['caption'].splitlines()),2)
            self.assertNotIn('Na conversa, fala-se',row['caption'])
            q.db.execute("UPDATE publication_transcripts SET digest='stale'")
            q.db.commit()
            self.assertNotEqual(ui_api.listing()['clips'][0].get('context'),'conservative')
            q.db.execute('UPDATE publication_transcripts SET digest=?',(sha,))
            q.db.commit()
            ui_api.enqueue(self.ident,self.body)
            row=ui_api.listing()['clips'][0]
            self.assertEqual(row['state'],'QUEUED')
            self.assertNotEqual(row.get('context'),'conservative')
        finally:q.db.close()
    def test_long_transcript_remains_evidence_not_caption(self):
        phrase='Eu não sabia desse lugar, primeira vez que eu estou vindo na equipe, aquela ele copo tá pedindo para ser roubado e tu achas que eu não vou?'
        row={'caption':phrase+'\n#Clipes','excerpt':phrase,'context':'transcript'}
        ui_api.concise_transcript(row,phrase)
        self.assertEqual(row['context'],'transcript_only')
        self.assertEqual(row['caption'],'')
        self.assertEqual(row['excerpt'],phrase)
    def test_short_complete_quote_is_evidence_only(self):
        phrase='Eu preciso terminar essa missão antes de voltar.'
        row={'caption':'Trecho da live\n#Clipes','excerpt':phrase,'context':'transcript'}
        ui_api.concise_transcript(row,phrase)
        self.assertEqual(row['context'],'transcript_only')
        self.assertEqual(row['caption'],'')
        self.assertEqual(row['excerpt'],phrase)
    def test_fallback_neutral_and_contextual(self):
        self.assertIn('Qual é o desafio?',ui_api.fallback_caption('gabepeixe','Desafio ainda, eu me desafio.'))
        self.assertIn('Que máquina é essa?',ui_api.fallback_caption('gabepeixe','Nossa, olha essa máquina no meu frente.'))
        self.assertIn('Momento da live de gabepeixe',ui_api.fallback_caption('gabepeixe'))
        self.assertNotIn('130 mil',ui_api.fallback_caption('gabepeixe','Desafio de 130 mil.'))
    def test_full_transcript_topics(self):
        self.assertIn('#Moto',ui_api.fallback_caption('gabepeixe','Olha a moto nova.'))
        self.assertIn('#Missao',ui_api.fallback_caption('gabepeixe','Essa missão está difícil.'))
        self.assertIn('#Corrida',ui_api.fallback_caption('gabepeixe','Começou a corrida.'))
    def test_streamer_profile_tags(self):
        caption=ui_api.profile_caption('Pular de moto?\n#Gabepeixe #Moto #Clipes #Lives','@Gabepeixe')
        tags=caption.splitlines()[-1].split()
        self.assertEqual(tags,['#gabepeixe','#loud','#gta6','#Moto','#Clipes'])
        self.assertEqual(caption,ui_api.profile_caption(caption,'gabepeixe'))
    def test_profile_other_game_suppresses_default(self):
        caption=ui_api.profile_caption('Construir uma casa?\n#Minecraft #gta6','gabepeixe','Jogando Minecraft')
        self.assertIn('#loud',caption)
        self.assertNotIn('#gta6',caption)
        self.assertIn('#Minecraft',caption)
        self.assertNotIn('#gta6',ui_api.profile_caption('Uma missão?','gabepeixe','GTA V'))
    def test_profile_does_not_tag_other_streamer(self):
        caption='Pular de moto?\n#Clipes'
        self.assertEqual(ui_api.profile_caption(caption,'outro'),caption)
        self.assertEqual(ui_api.profile_caption('','gabepeixe'),'')
    def test_profile_applies_to_provisional_caption_only_before_approval(self):
        q=Queue(self.home,self.source)
        q.db.execute("UPDATE clips SET source_name='gabepeixe'")
        q.db.commit();q.db.close()
        # The source DB also supplies the title and streamer to context_map.
        # Use a generic title so this fixture actually exercises the fallback.
        with sqlite3.connect(self.source/'next.sqlite3') as db:
            db.execute("UPDATE clips SET title='Trecho da transmissão',source_name='gabepeixe' WHERE id=?",(self.ident,))
        row=ui_api.listing()['clips'][0]
        self.assertEqual(row['context'],'missing')
        self.assertIn('#loud',row['fallback_caption'])
        self.assertIn('#gta6',row['fallback_caption'])
        self.finish_audio()
        ui_api.enqueue(self.ident,self.body)
        row=ui_api.listing()['clips'][0]
        self.assertEqual(row['state'],'QUEUED')
        self.assertNotIn('fallback_caption',row)
    def test_profile_applies_to_existing_contextual_title(self):
        q=Queue(self.home,self.source)
        q.db.execute("UPDATE clips SET source_name='gabepeixe'")
        q.db.commit();q.db.close()
        with sqlite3.connect(self.source/'next.sqlite3') as db:
            db.execute("UPDATE clips SET title='Pular de moto',source_name='gabepeixe' WHERE id=?",(self.ident,))
        row=ui_api.listing()['clips'][0]
        self.assertEqual(row['context'],'title')
        self.assertIn('#loud',row['caption'])
        self.assertIn('#gta6',row['caption'])
        self.assertNotIn('fallback_caption',row)
    def test_real_audio_progress(self):
        self.assertEqual(ui_api.audio_progress(False,'RUNNING',{'done_frames':960000,'total_frames':2400000}),40)
        self.assertEqual(ui_api.audio_progress(False,'RUNNING',{'done_frames':2400000,'total_frames':2400000}),99)
        self.assertEqual(ui_api.audio_progress(True,'READY',None),100)
        self.assertEqual(ui_api.audio_progress(False,'DEFERRED',{'done_frames':960000,'total_frames':2400000}),40)
        self.assertEqual(ui_api.audio_progress(False,'RUNNING',None),0)
    def test_listing_progress_matches_digest(self):
        self.finish_audio('RUNNING')
        q=Queue(self.home,self.source)
        try:
            from publisher_local.context_audio import save_progress
            row=q.db.execute('SELECT * FROM clips').fetchone()
            save_progress(q,row,480000,2400000,'TRANSCRIBING')
            with patch.object(ui_api,'context_service_state',return_value='ACTIVE'):
                item=ui_api.listing()['clips'][0]
                self.assertEqual(item['analysis_percent'],20)
                self.assertEqual(item['analysis_phase'],'TRANSCRIBING')
                q.db.execute("UPDATE context_progress SET digest='old'")
                q.db.commit()
                self.assertEqual(ui_api.listing()['clips'][0]['analysis_percent'],0)
        finally:q.db.close()
    def test_waiting_engine_visible(self):
        with sqlite3.connect(self.source/'next.sqlite3') as db:
            db.execute('CREATE TABLE jobs(state TEXT)')
            db.execute("INSERT INTO jobs VALUES('CAPTURING')")
        with patch.object(ui_api,'context_service_state',return_value='ACTIVE'):
            item=ui_api.listing()['clips'][0]
            self.assertEqual(item['analysis_phase'],'PENDING')
        with sqlite3.connect(self.source/'next.sqlite3') as db:
            db.execute("UPDATE jobs SET state='RENDERING'")
        with patch.object(ui_api,'context_service_state',return_value='ACTIVE'):
            item=ui_api.listing()['clips'][0]
            self.assertEqual(item['analysis_phase'],'WAITING_ENGINE')
            self.assertEqual(item['analysis_percent'],0)
            self.assertFalse(item['audio_ready'])
    def test_pending_and_failed_audio_cannot_schedule(self):
        for state in (None,'RUNNING','RETRY','DEFERRED','FAILED'):
            if state:self.finish_audio(state)
            self.assertFalse(ui_api.listing()['clips'][0]['audio_ready'])
            with self.assertRaisesRegex(ValueError,'análise do áudio'):
                ui_api.enqueue(self.ident,self.body)
    def test_stale_audio_cannot_schedule(self):
        self.finish_audio('DONE','old')
        self.assertFalse(ui_api.listing()['clips'][0]['audio_ready'])
        with self.assertRaises(ValueError):ui_api.enqueue(self.ident,self.body)
    def test_completed_without_reliable_caption_can_schedule_after_review(self):
        self.finish_audio('MANUAL')
        self.assertTrue(ui_api.listing()['clips'][0]['audio_ready'])
        self.assertEqual(ui_api.enqueue(self.ident,self.body)['state'],'QUEUED')
    def test_pending_audio_not_marked_insufficient(self):
        row=ui_api.listing()['clips'][0]
        self.assertEqual(row['analysis_state'],'PENDING')
    def test_worker_manual_and_stale_running(self):
        q=Queue(self.home,self.source)
        try:
            q.db.execute('CREATE TABLE context_work(clip_id TEXT PRIMARY KEY,digest TEXT,state TEXT,attempts INTEGER,retry_at REAL,updated REAL)')
            sha=q.db.execute('SELECT digest FROM clips WHERE id=?',(self.ident,)).fetchone()[0]
            q.db.execute('INSERT INTO context_work VALUES(?,?,?,?,?,?)',(self.ident,sha,'RUNNING',0,0,0))
            q.db.commit()
            self.assertEqual(ui_api.listing()['clips'][0]['analysis_state'],'DEFERRED')
            q.db.execute("UPDATE context_work SET state='MANUAL'")
            q.db.commit()
            self.assertEqual(ui_api.listing()['clips'][0]['analysis_state'],'MANUAL')
            q.db.execute("UPDATE context_work SET digest='old'")
            q.db.commit()
            self.assertEqual(ui_api.listing()['clips'][0]['analysis_state'],'PENDING')
        finally:q.db.close()
    def test_context_pause_independent_of_publishing(self):
        (self.home/'context.stop').touch()
        data=ui_api.listing()
        self.assertEqual(data['context_service'],'PAUSED')
        self.assertFalse(data['paused'])
    def test_delete_queued_removes_video_and_cancels_pending(self):
        self.finish_audio()
        ui_api.enqueue(self.ident,self.body)
        self.assertTrue(ui_api.delete_local(self.ident)['ok'])
        self.assertFalse((self.source/'clips'/'video.mp4').exists())
        self.assertEqual(ui_api.listing()['clips'],[])
        q=Queue(self.home,self.source)
        try:
            q.scan()
            self.assertEqual(q.db.execute('SELECT state FROM clips').fetchone()[0],'DELETED')
            self.assertEqual(q.db.execute('SELECT state FROM zernio_submissions').fetchone()[0],'CANCELLED')
        finally:q.db.close()
    def test_delete_pending_gemini_clip_keeps_remote_handle_for_cleanup(self):
        q=Queue(self.home,self.source)
        try:
            q.db.execute('''CREATE TABLE gemini_work(clip_id TEXT,digest TEXT,version TEXT,state TEXT,remote_name TEXT,retry_at REAL,attempts INTEGER,updated REAL,result_json TEXT,error_code TEXT,input_tokens INTEGER,output_tokens INTEGER,estimated_tokens INTEGER,PRIMARY KEY(clip_id,digest,version))''')
            row=q.db.execute('SELECT digest FROM clips WHERE id=?',(self.ident,)).fetchone()
            q.db.execute("INSERT INTO gemini_work(clip_id,digest,version,state,remote_name,updated,result_json) VALUES(?,?,'gemini-video-v1','PROCESSING','files/remote-a',1,'{}')",(self.ident,row['digest']))
            q.db.commit()
        finally:q.db.close()
        self.assertTrue(ui_api.delete_local(self.ident)['ok'])
        q=Queue(self.home,self.source)
        try:
            row=q.db.execute('SELECT state,remote_name,error_code,result_json FROM gemini_work').fetchone()
            self.assertEqual((row['state'],row['remote_name'],row['error_code'],row['result_json']),('CLEANUP','files/remote-a','CLIP_DELETED',''))
        finally:q.db.close()
    def test_delete_published_keeps_remote_history_and_limits(self):
        self.finish_audio()
        ui_api.enqueue(self.ident,self.body)
        q=Queue(self.home,self.source)
        q.db.execute("UPDATE zernio_submissions SET state='PUBLISHED',remote_id='remote',attempted_at=123")
        q.db.commit();q.db.close()
        ui_api.delete_local(self.ident)
        self.assertEqual(ui_api.listing()['counts'],{})
        q=Queue(self.home,self.source)
        try:
            row=q.db.execute('SELECT state,remote_id,attempted_at,payload FROM zernio_submissions').fetchone()
            self.assertEqual(tuple(row),('PUBLISHED','remote',123,None))
        finally:q.db.close()
    def test_delete_inflight_is_blocked(self):
        self.finish_audio()
        ui_api.enqueue(self.ident,self.body)
        q=Queue(self.home,self.source)
        q.db.execute("UPDATE zernio_submissions SET state='SUBMITTED'")
        q.db.commit();q.db.close()
        with self.assertRaises(ValueError):ui_api.delete_local(self.ident)
        self.assertTrue((self.source/'clips'/'video.mp4').exists())
    def test_legacy_deleted_review_not_visible(self):
        with sqlite3.connect(self.source/'next.sqlite3') as db:
            db.execute('DELETE FROM clips WHERE id=?',(self.ident,))
        self.assertEqual(ui_api.listing()['clips'],[])
    def test_delete_review_clears_cached_transcript(self):
        q=Queue(self.home,self.source)
        q.db.execute('CREATE TABLE publication_transcripts(clip_id TEXT PRIMARY KEY,digest TEXT,text TEXT)')
        q.db.execute('INSERT INTO publication_transcripts VALUES(?,?,?)',(self.ident,'digest','fala'))
        q.db.commit();q.db.close()
        ui_api.delete_local(self.ident)
        q=Queue(self.home,self.source)
        try:self.assertEqual(q.db.execute('SELECT count(*) FROM publication_transcripts').fetchone()[0],0)
        finally:q.db.close()
    def test_missing_consent(self):
        with self.assertRaises(ValueError):ui_api.enqueue(self.ident,dict(self.body,consent=False))
    def test_privacy_required(self):
        with self.assertRaises(ValueError):ui_api.enqueue(self.ident,dict(self.body,privacy=''))
    def test_disabled_interaction(self):
        with self.assertRaises(ValueError):ui_api.enqueue(self.ident,dict(self.body,allow_duet=True))
    def test_account_mismatch(self):
        with self.assertRaises(ValueError):ui_api.enqueue(self.ident,dict(self.body,account='other'))
    def test_approval_only_queues(self):
        self.finish_audio()
        self.assertEqual(ui_api.enqueue(self.ident,self.body)['state'],'QUEUED')
        self.assertEqual(ui_api.listing()['counts'],{'QUEUED':1})
        with self.assertRaises(ValueError):ui_api.enqueue(self.ident,self.body)
        q=Queue(self.home,self.source)
        row=q.db.execute('SELECT * FROM zernio_submissions').fetchone()
        self.assertIsNone(row['remote_id'])
        self.assertTrue(json.loads(row['payload'])['settings']['express_consent_given'])
        q.db.close()
    def test_draft_queue_preserves_caption_and_prevents_duplicate(self):
        self.finish_audio()
        body=dict(self.body,delivery_mode='draft',caption='Um convite? 👀\n#Clipes')
        self.assertEqual(ui_api.enqueue(self.ident,body)['state'],'QUEUED')
        q=Queue(self.home,self.source)
        try:
            payload=json.loads(q.db.execute('SELECT payload FROM zernio_submissions').fetchone()[0])
            self.assertIs(payload['settings']['draft'],True)
            self.assertEqual(ui_api.listing()['clips'][0]['caption'],body['caption'])
            self.assertEqual(ui_api.listing()['clips'][0]['delivery_mode'],'draft')
            self.assertNotIn('payload',ui_api.listing()['clips'][0])
            q.db.execute("UPDATE zernio_submissions SET state='DRAFT'")
            q.db.commit()
            self.assertEqual(ui_api.listing()['counts'],{'DRAFT':1})
            with self.assertRaises(ValueError):ui_api.enqueue(self.ident,self.body)
        finally:q.db.close()
    def test_unknown_delivery_mode(self):
        self.finish_audio()
        with self.assertRaises(ValueError):ui_api.enqueue(self.ident,dict(self.body,delivery_mode='unknown'))
    def test_pause(self):
        ui_api.set_pause(True)
        self.assertTrue(ui_api.listing()['paused'])
        ui_api.set_pause(False)
        self.assertFalse(ui_api.listing()['paused'])

if __name__=='__main__':unittest.main()
