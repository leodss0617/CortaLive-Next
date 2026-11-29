import contextlib
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from publisher_local.queue_local import Queue
from publisher_local import context_worker as w, gemini_worker, gemini_api

class ContextWorkerTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        root=Path(self.tmp.name)
        self.q=Queue(root/'queue',root/'source')
        w.init(self.q)
        self.q.db.execute("INSERT INTO clips(id,filename,digest,score,duration,caption,created) VALUES('a','a.mp4','hash-a',95,90,'a',1)")
        self.q.db.commit()
    def tearDown(self):
        self.q.db.close()
        self.tmp.cleanup()
    def test_existing_context_worker_routes_to_gemini_without_real_network(self):
        from publisher_local.queue_local import digest
        from datetime import timezone
        (self.q.source/'clips').mkdir(parents=True)
        video=self.q.source/'clips'/'a.mp4';video.write_bytes(b'isolation fixture')
        sha=digest(video)
        self.q.db.execute("UPDATE clips SET digest=? WHERE id='a'",(sha,));self.q.db.commit()
        with contextlib.closing(sqlite3.connect(self.q.source/'next.sqlite3')) as db, db:
            db.execute('''CREATE TABLE clips(id TEXT,filename TEXT,title TEXT,score REAL,duration REAL,
                created REAL,source_name TEXT,transcript TEXT)''')
            db.execute("INSERT INTO clips VALUES('a','a.mp4','Título original',95,90,1,'Streamer','')")
            db.execute('CREATE TABLE jobs(state TEXT)')
        gemini_api.save_settings({'api_key':'TEST_KEY_NOT_REAL_012345678901234567890','enabled':True,
            'free_project_confirmed':True,'google_media_consent':True,'model':'gemini-3.5-flash-lite','rpm':5,'tpm':200000,'rpd':50,'quota_confirmed':True},self.q.home)
        with patch.object(gemini_worker,'PACIFIC',timezone.utc), \
             patch.object(w,'whisper_binary',return_value=None), \
             patch.object(w,'MODEL',Path('/missing-whisper-model')), \
             patch.object(gemini_api,'list_files',return_value=[]), \
             patch.object(gemini_api,'list_models',return_value={'compatible':True,'selected_model_available':True}), \
             patch.object(gemini_api,'upload_video',return_value={'file':{'name':'files/fake','uri':'https://generativelanguage.googleapis.com/files/fake','state':'PROCESSING'}}):
            self.assertEqual(w.tick(self.q,100),'GEMINI_VIDEO_ENVIADO')
        self.assertEqual(self.q.db.execute("SELECT state FROM clips WHERE id='a'").fetchone()[0],'REVIEW')
        self.assertEqual(self.q.db.execute('SELECT state FROM gemini_work').fetchone()[0],'PROCESSING')

    def test_gemini_upload_is_prioritized_when_local_audio_slot_is_busy(self):
        with patch.object(self.q,'scan'), patch.object(w,'audio_slot_available',return_value=False), \
             patch('publisher_local.gemini_worker.tick',return_value='GEMINI_VIDEO_ENVIADO') as gemini:
            self.assertEqual(w.tick(self.q,100),'GEMINI_VIDEO_ENVIADO')
        gemini.assert_called_once_with(self.q,100)

    def test_global_gemini_auth_block_does_not_start_local_analysis(self):
        row={'id':'a','digest':'hash-a','text':None,'state':None,'attempts':None,'retry_at':None}
        with patch.object(self.q,'scan'),patch.object(gemini_worker,'tick',return_value='GEMINI_AUTH_BLOQUEADA'), \
             patch.object(w,'audio_slot_available',return_value=True),patch.object(w,'source_ids',return_value={'a'}), \
             patch.object(w,'select',return_value=row),patch.object(w,'analyze_with_visual',side_effect=AssertionError('local analysis must stay idle while Gemini authorization is globally blocked')):
            self.assertEqual(w.tick(self.q,100),'GEMINI_AUTH_BLOQUEADA')

    def test_gemini_queue_skips_clips_with_existing_zernio_attempt(self):
        from datetime import timezone
        from publisher_local import gemini_worker
        self.q.db.execute("INSERT INTO zernio_submissions(clip_id,digest,state) VALUES('a','hash-a','QUEUED')")
        self.q.source.mkdir(parents=True,exist_ok=True)
        with contextlib.closing(sqlite3.connect(self.q.source/'next.sqlite3')) as db, db:
            db.execute('CREATE TABLE clips(id TEXT)')
            db.execute("INSERT INTO clips VALUES('a')")
        self.q.db.commit()
        with patch.object(gemini_api,'_read_secret',return_value={'enabled':True,'free_project_confirmed':True,
             'google_media_consent':True,'model':'gemini-2.5-flash-lite','rpm':5,'tpm':200000,'rpd':50}), \
             patch.object(gemini_worker,'PACIFIC',timezone.utc), patch.object(gemini_api,'list_files',return_value=[]), \
             patch.object(gemini_api,'list_models',return_value={'compatible':True,'selected_model_available':True}), patch.object(gemini_api,'upload_video') as upload:
            self.assertEqual(gemini_worker.tick(self.q,100),'GEMINI_SEM_PENDENCIAS')
        upload.assert_not_called()

    def test_visual_fallback_resumes_without_repeating_audio(self):
        from publisher_local import visual_context as v
        from publisher_local.queue_local import digest
        (self.q.source/'clips').mkdir(parents=True)
        video=self.q.source/'clips'/'a.mp4'
        video.write_bytes(b'fixture')
        sha=digest(video)
        self.q.db.execute("UPDATE clips SET digest=? WHERE id='a'",(sha,))
        self.q.db.commit()
        self.q.source.mkdir(parents=True,exist_ok=True)
        with contextlib.closing(sqlite3.connect(self.q.source/'next.sqlite3')) as db, db:
            db.execute('CREATE TABLE clips(id TEXT)')
            db.execute("INSERT INTO clips VALUES('a')")
            db.execute('CREATE TABLE jobs(state TEXT)')
        row=w.select(self.q,100)
        found={'title':'Um convite para o grupo? 👀','tag':'#Grupo','evidence':'mas me querem no grupo'}
        with patch.object(v,'available',return_value=True),patch.object(w,'analyze',return_value=False) as audio,patch.object(v,'inspect_video',side_effect=[w.AnalysisDeferred(),found]):
            with self.assertRaises(w.AnalysisDeferred):w.analyze_with_visual(self.q,row)
            self.assertEqual(v.visual_row(self.q,row)['state'],'PENDING')
            self.assertTrue(w.analyze_with_visual(self.q,row))
            audio.assert_called_once()
        self.assertEqual(v.visual_row(self.q,row)['title'],found['title'])
        self.assertEqual(self.q.db.execute('SELECT count(*) FROM zernio_submissions').fetchone()[0],0)
    def test_visual_backfill_preserves_approved_and_existing_evidence(self):
        from publisher_local import visual_context as v
        from publisher_local.queue_local import digest
        (self.q.source/'clips').mkdir(parents=True)
        video=self.q.source/'clips'/'a.mp4'
        video.write_bytes(b'fixture')
        sha=digest(video)
        self.q.db.execute("UPDATE clips SET digest=? WHERE id='a'",(sha,))
        self.q.db.commit()
        self.q.source.mkdir(parents=True,exist_ok=True)
        with contextlib.closing(sqlite3.connect(self.q.source/'next.sqlite3')) as db, db:
            db.execute('CREATE TABLE clips(id TEXT)')
            db.execute("INSERT INTO clips VALUES('a')")
            db.execute('CREATE TABLE jobs(state TEXT)')
        row=w.select(self.q,100)
        w.record(self.q,row,'DONE',0,0,100)
        v.save_visual(self.q,row,'DONE',True,{'title':'Um convite para o grupo?','tag':'#Grupo','evidence':'me querem no grupo'})
        with patch.object(v,'available',return_value=True),patch.object(v,'inspect_video',return_value=None) as scan:
            self.assertEqual(w.visual_backfill(self.q,{'a'}),'VISUAL_SEM_EVIDENCIA')
            self.assertEqual(v.visual_row(self.q,row)['tag'],'#Grupo')
            self.assertEqual(w.visual_backfill(self.q,{'a'}),'VISUAL_SEM_PENDENCIAS')
            scan.assert_called_once()
        self.assertEqual(self.q.db.execute('SELECT state FROM context_work').fetchone()[0],'DONE')
        self.assertEqual(self.q.db.execute('SELECT count(*) FROM zernio_submissions').fetchone()[0],0)
    def test_decoding_profile_preserves_live_capture_priority(self):
        from publisher_local.context_audio import decoding_profile
        self.q.source.mkdir(exist_ok=True)
        with contextlib.closing(sqlite3.connect(self.q.source/'next.sqlite3')) as db, db:
            db.execute('CREATE TABLE jobs(state TEXT)')
            db.commit()
            self.assertEqual(decoding_profile(self.q),('4','1'))
            db.execute("INSERT INTO jobs VALUES('CAPTURING')")
            db.commit()
            self.assertEqual(decoding_profile(self.q),('2','2'))
            db.execute("UPDATE jobs SET state='RECONNECTING'")
            db.commit()
            self.assertEqual(decoding_profile(self.q),('2','2'))
            db.execute("UPDATE jobs SET state='DONE'")
            db.commit()
            self.assertEqual(decoding_profile(self.q),('4','1'))
    def test_audio_inference_defers_when_capture_becomes_active(self):
        from publisher_local.context_audio import analyze, AnalysisDeferred
        self.q.source.mkdir(exist_ok=True)
        with contextlib.closing(sqlite3.connect(self.q.source/'next.sqlite3')) as db, db:
            db.execute('CREATE TABLE jobs(state TEXT)')
            db.execute("INSERT INTO jobs VALUES('CAPTURING')")
            db.execute('CREATE TABLE clips(id TEXT)')
            db.execute("INSERT INTO clips VALUES('a')")
            db.commit()
        with self.assertRaises(AnalysisDeferred):
            analyze(self.q, 'a')
    def test_low_ram_defers_before_starting_an_inference_process(self):
        from publisher_local.context_audio import guarded_run, AnalysisDeferred
        with patch('publisher_local.context_audio.available_ram_kb',return_value=900_000), \
             patch('publisher_local.context_audio.subprocess.Popen') as popen:
            with self.assertRaises(AnalysisDeferred):
                guarded_run(['fake-inference'],10,lambda:None)
        popen.assert_not_called()
    def test_deleted_old_entries_cannot_starve_the_only_visible_clip(self):
        self.q.source.mkdir(exist_ok=True)
        self.q.source.mkdir(parents=True,exist_ok=True)
        with contextlib.closing(sqlite3.connect(self.q.source/'next.sqlite3')) as db, db:
            db.execute('CREATE TABLE clips(id TEXT)')
            db.execute("INSERT INTO clips VALUES('b')")
        self.q.db.execute("INSERT INTO clips(id,filename,digest,score,duration,caption,created) VALUES('b','b.mp4','hash-b',86.7,120,'b',2)")
        self.q.db.commit()
        old=w.select(self.q,100)
        w.record(self.q,old,'DEFERRED',0,0,100)
        with patch.object(w,'audio_slot_available',return_value=True),patch.object(w,'whisper_binary',return_value='whisper'),patch.object(w,'MODEL') as m,patch.object(self.q,'scan'),patch.object(w,'analyze',return_value=True) as analyze:
            m.is_file.return_value=True
            self.assertEqual(w.tick(self.q,101),'CONTEXTO_PRONTO')
            self.assertEqual(analyze.call_args.args[1],'b')
            self.assertEqual(w.tick(self.q,102),'SEM_PENDENCIAS')
        self.assertEqual(self.q.db.execute("SELECT state FROM context_work WHERE clip_id='a'").fetchone()[0],'DEFERRED')
        self.assertEqual(self.q.db.execute("SELECT state FROM context_work WHERE clip_id='b'").fetchone()[0],'DONE')
        self.assertEqual(self.q.db.execute('SELECT count(*) FROM clips').fetchone()[0],2)
        self.assertEqual(self.q.db.execute('SELECT count(*) FROM zernio_submissions').fetchone()[0],0)
    def test_source_database_error_does_not_fake_empty_queue(self):
        with self.assertRaises(sqlite3.Error):w.source_ids(self.q)
    def test_fifo_ignores_score(self):
        self.q.db.execute("UPDATE clips SET score=85 WHERE id='a'")
        self.q.db.execute("INSERT INTO clips(id,filename,digest,score,duration,caption,created) VALUES('b','b.mp4','hash-b',99,90,'b',2)")
        self.q.db.commit()
        self.assertEqual(w.select(self.q,100)['id'],'a')
    def test_resume_retains_matching_blocks(self):
        from publisher_local.context_audio import save_progress,init_blocks,save_block,completed_blocks
        row=w.select(self.q,100)
        init_blocks(self.q)
        save_block(self.q,row,1,30,90,'Vamos comprar um carro novo.')
        save_progress(self.q,row,30,90,'TRANSCRIBING')
        with patch.object(w,'audio_slot_available',return_value=True),patch.object(w,'whisper_binary',return_value='whisper'),patch.object(w,'MODEL') as m,patch.object(self.q,'scan'),patch.object(w,'source_ids',return_value={'a'}),patch.object(w,'analyze',side_effect=w.AnalysisDeferred):
            m.is_file.return_value=True
            self.assertEqual(w.tick(self.q,100),'ANALISE_ADIADA')
        self.assertEqual(self.q.db.execute('SELECT done_frames FROM context_progress').fetchone()[0],30)
        self.assertEqual(completed_blocks(self.q,row,90)[1]['frames'],30)
        self.assertEqual(completed_blocks(self.q,dict(row,digest='changed'),90),{})
        self.assertEqual(completed_blocks(self.q,row,91),{})
    def test_empty_old_result_retried_only_once(self):
        row=w.select(self.q,100)
        w.record(self.q,row,'MANUAL',0,0,100)
        self.assertIsNone(w.select(self.q,101))
        w.retry_old_empty_results(self.q)
        self.assertEqual(w.select(self.q,101)['id'],'a')
        w.record(self.q,row,'MANUAL',0,0,102)
        w.retry_old_empty_results(self.q)
        self.assertIsNone(w.select(self.q,103))
    def test_interrupted_work_with_cached_text_is_not_stuck(self):
        row=w.select(self.q,100)
        w.record(self.q,row,'RUNNING',0,0,100)
        self.q.db.execute("INSERT INTO publication_transcripts VALUES('a','hash-a','Vamos comprar um carro novo no GTA.')")
        self.q.db.commit()
        self.assertEqual(w.select(self.q,101)['id'],'a')
    def test_reuses_renderer_transcript_without_whisper(self):
        import time
        from publisher_local.context_audio import analyze
        from publisher_local.queue_local import digest
        (self.q.source/'clips').mkdir(parents=True)
        video=self.q.source/'clips'/'a.mp4'
        video.write_bytes(b'fixture only')
        sha=digest(video)
        self.q.db.execute("UPDATE clips SET digest=? WHERE id='a'",(sha,))
        self.q.db.commit()
        speech=('Vamos buscar aquele carro perto da ponte. Precisamos chegar antes do fechamento da garagem. '
                'Depois podemos devolver a moto para o mecânico e conversar sobre a próxima missão. '
                'O motorista esqueceu a chave dentro do caminhão.')
        with contextlib.closing(sqlite3.connect(self.q.source/'next.sqlite3')) as db, db:
            db.execute('CREATE TABLE jobs(state TEXT)')
            db.execute('CREATE TABLE clips(id TEXT,title TEXT,source_name TEXT,transcript TEXT)')
            db.execute('INSERT INTO clips VALUES(?,?,?,?)',('a','Trecho da transmissão','gabepeixe',speech))
        with patch('publisher_local.context_audio.whisper_binary',return_value=None),patch('publisher_local.context_audio.guarded_run') as run:
            self.assertTrue(analyze(self.q,'a'))
            run.assert_not_called()
        self.assertEqual(self.q.db.execute('SELECT text FROM publication_transcripts').fetchone()[0],speech)
    def test_matching_transcript_skipped(self):
        self.q.db.execute("INSERT INTO publication_transcripts VALUES('a','hash-a','Vamos comprar um carro novo no GTA.')")
        self.q.db.commit()
        self.assertIsNone(w.select(self.q,100))
    def test_old_digest_not_skipped(self):
        self.q.db.execute("INSERT INTO publication_transcripts VALUES('a','old','Vamos comprar um carro novo no GTA.')")
        self.q.db.commit()
        self.assertEqual(w.select(self.q,100)['id'],'a')
    def test_manual_result_not_repeated(self):
        row=w.select(self.q,100)
        w.record(self.q,row,'MANUAL',0,0,100)
        self.assertIsNone(w.select(self.q,101))
    def test_retry_delayed(self):
        row=w.select(self.q,100)
        w.record(self.q,row,'RETRY',1,400,100)
        self.assertIsNone(w.select(self.q,399))
        self.assertEqual(w.select(self.q,400)['id'],'a')
    def test_stopped_no_audio(self):
        (self.q.home/'context.stop').touch()
        with patch.object(w,'analyze') as a:
            self.assertEqual(w.tick(self.q),'PAUSADO')
            a.assert_not_called()
    def test_progress_reset_for_new_attempt(self):
        from publisher_local.context_audio import save_progress
        row=w.select(self.q,100)
        save_progress(self.q,row,30,90,'TRANSCRIBING')
        with patch.object(w,'audio_slot_available',return_value=True),patch.object(w,'whisper_binary',return_value='whisper'),patch.object(w,'MODEL') as m,patch.object(self.q,'scan'),patch.object(w,'source_ids',return_value={'a'}),patch.object(w,'analyze',side_effect=w.AnalysisDeferred):
            m.is_file.return_value=True
            self.assertEqual(w.tick(self.q,100),'ANALISE_ADIADA')
            self.assertEqual(self.q.db.execute('SELECT count(*) FROM context_progress').fetchone()[0],0)
    def test_render_priority(self):
        with patch.object(w,'audio_slot_available',return_value=False),patch.object(self.q,'scan'),patch.object(w,'analyze') as a:
            self.assertEqual(w.tick(self.q),'AGUARDANDO_RENDERIZACAO')
            a.assert_not_called()
    def test_capture_and_reconnect_allow_audio_but_rendering_blocks(self):
        from publisher_local.context_audio import audio_slot_available
        self.q.source.mkdir(exist_ok=True)
        with contextlib.closing(sqlite3.connect(self.q.source/'next.sqlite3')) as db, db:
            db.execute('CREATE TABLE jobs(state TEXT)')
            db.execute('CREATE TABLE marks(status TEXT)')
            for state in ('CAPTURING','RECONNECTING','CONNECTING','QUEUED','ANALYZING'):
                db.execute('DELETE FROM jobs')
                db.execute('INSERT INTO jobs VALUES(?)',(state,))
                db.commit()
                self.assertTrue(audio_slot_available(self.q),state)
            db.execute("INSERT INTO marks VALUES('pending')")
            db.commit()
            self.assertTrue(audio_slot_available(self.q))
            db.execute("UPDATE marks SET status='rendering'")
            db.commit()
            self.assertFalse(audio_slot_available(self.q))
            db.execute('DELETE FROM marks')
            db.execute("UPDATE jobs SET state='RENDERING'")
            db.commit()
            self.assertFalse(audio_slot_available(self.q))
    def test_success_only_records_context(self):
        with patch.object(w,'audio_slot_available',return_value=True),patch.object(w,'whisper_binary',return_value='whisper'),patch.object(w,'MODEL') as m,patch.object(self.q,'scan'),patch.object(w,'source_ids',return_value={'a'}),patch.object(w,'analyze',return_value=True):
            m.is_file.return_value=True
            self.assertEqual(w.tick(self.q,100),'CONTEXTO_PRONTO')
            self.assertIsNone(w.select(self.q,101))
            self.assertEqual(self.q.db.execute('SELECT count(*) FROM zernio_submissions').fetchone()[0],0)
    def test_defer_does_not_consume_attempt(self):
        with patch.object(w,'audio_slot_available',return_value=True),patch.object(w,'whisper_binary',return_value='whisper'),patch.object(w,'MODEL') as m,patch.object(self.q,'scan'),patch.object(w,'source_ids',return_value={'a'}),patch.object(w,'analyze',side_effect=w.AnalysisDeferred):
            m.is_file.return_value=True
            self.assertEqual(w.tick(self.q,100),'ANALISE_ADIADA')
            self.assertEqual(self.q.db.execute('SELECT attempts FROM context_work').fetchone()[0],0)

if __name__=='__main__':unittest.main()
