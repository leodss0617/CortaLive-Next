import contextlib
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
    def test_sequence_link_requires_explicit_acceptance_and_survives_restart(self):
        from publisher_local.gemini_worker import VERSION,init as init_gemini
        from core.clip_series import read_history
        q=Queue(self.home,self.source)
        try:
            clip=q.db.execute('SELECT * FROM clips WHERE id=?',(self.ident,)).fetchone()
            init_gemini(q)
            result={'titles':['Título recomendado número um','Alternativa contextual','Terceiro título bom'],
              'best_title_index':0,'caption':'Legenda factual','hashtags':['#Games','#Live','#Clipes','#Reacao','#Momento'],
              'quality_score':90,'engagement_score':80,'category':'jogos','main_subject':'resgate','summary':'Resgate na floresta.',
              'start_seconds':1,'end_seconds':30,'cut_incomplete':False,'speaker_distinction':'uncertain',
              'evidence':[{'start_seconds':2,'end_seconds':5,'text':'pegadas iniciais','confidence':0.9},{'start_seconds':28,'end_seconds':30,'text':'fim do resgate','confidence':0.9}],
              'continuity_candidate_ids':['next-clip'],'continuity_confidence':0.85,'continuity_reason':'Mesmo resgate e mesmas pegadas.'}
            q.db.execute("INSERT INTO gemini_work(clip_id,digest,version,state,result_json,updated) VALUES(?,?,?,'DONE',?,?)",
                (self.ident,clip['digest'],VERSION,json.dumps(result),time.time()))
            q.db.commit()
            (self.source/'clips'/'next.mp4').write_bytes(b'next test media')
            with contextlib.closing(sqlite3.connect(self.source/'next.sqlite3')) as db, db:
                db.execute('DROP TABLE clips')
                db.execute('''CREATE TABLE clips(id TEXT,filename TEXT,title TEXT,score REAL,duration REAL,
                    created REAL,source_name TEXT,job_id TEXT,source_platform TEXT,source_stream_id TEXT,
                    source_channel_id TEXT,sequence_connection TEXT,sequence_start REAL,transcript TEXT)''')
                db.executemany('INSERT INTO clips VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',[
                    (self.ident,'video.mp4','Resgate do cachorro perdido',95,90,1,'Streamer','live-a','kick','stream-a','channel-a','conn-a',0,
                     'Resgate do cachorro perdido na floresta, encontramos pegadas perto da ponte.'),
                    ('next-clip','next.mp4','Resgate do cachorro perdido',95,90,2,'Streamer','live-a','kick','stream-a','channel-a','conn-a',140,
                     'Resgate do cachorro perdido seguimos pegadas pela ponte na floresta.')])
            with self.assertRaises(ValueError):ui_api.accept_sequence(self.ident,{'candidate_id':'next-clip','accept':False})
            q.db.execute("UPDATE gemini_work SET result_json='[]' WHERE clip_id=?",(self.ident,));q.db.commit()
            with self.assertRaisesRegex(ValueError,'Sugestão Gemini inválida'):ui_api.accept_sequence(self.ident,{'candidate_id':'next-clip','accept':True})
            q.db.execute("UPDATE gemini_work SET result_json=? WHERE clip_id=?",(json.dumps(result),self.ident));q.db.commit()
            accepted=ui_api.accept_sequence(self.ident,{'candidate_id':'next-clip','accept':True})
            self.assertTrue(accepted['accepted'])
            q.db.close()
            with patch.object(ui_api,'SOURCE',self.source):persisted=ui_api.accepted_sequence_links()
            self.assertEqual(persisted[0]['provenance'],'gemini-video-v1:human-accepted')
            (self.source/'clips'/'video.mp4').write_bytes(b'changed original media')
            with patch.object(ui_api,'SOURCE',self.source):self.assertEqual(ui_api.accepted_sequence_links(),[])
            with contextlib.closing(sqlite3.connect(self.source/'next.sqlite3')) as db, db:
                db.row_factory=sqlite3.Row
                self.assertEqual(len(read_history(db.execute('SELECT * FROM clips'),persisted)),1)
        finally:
            try:q.db.close()
            except sqlite3.Error:pass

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
              'quality_score':85,'start_seconds':2,'end_seconds':60,'cut_incomplete':False,
              'evidence':[{'start_seconds':2,'end_seconds':8,'text':'Início','confidence':0.9},{'start_seconds':55,'end_seconds':60,'text':'Fim','confidence':0.9}]}
            q.db.execute("INSERT INTO gemini_work(clip_id,digest,version,state,result_json) VALUES(?,?,?,'DONE',?)",
                (self.ident,clip['digest'],VERSION,json.dumps(result)))
            q.db.commit()
            with patch.object(ui_api,'context_map',return_value={self.ident:{'context':'missing','caption':'','excerpt':''}}):
                item=ui_api.listing()['clips'][0]
            self.assertEqual(item['context'],'gemini')
            self.assertTrue(item['audio_ready'])
            self.assertEqual(item['caption'],'Título recomendado número um\nLegenda factual\n#Games #Live #Clipes #Reacao #Momento')
            ui_api.enqueue(self.ident,dict(self.body,caption=item['caption']))
            saved=json.loads(q.db.execute('SELECT payload FROM zernio_submissions').fetchone()[0])
            self.assertEqual(saved['caption'],item['caption'])
        finally:q.db.close()

    def test_poor_gemini_requires_human_review_even_when_local_audio_is_ready(self):
        from publisher_local.gemini_worker import VERSION
        self.finish_audio('MANUAL')
        q=Queue(self.home,self.source)
        try:
            clip=q.db.execute('SELECT * FROM clips WHERE id=?',(self.ident,)).fetchone()
            q.db.execute('''CREATE TABLE gemini_work(clip_id TEXT,digest TEXT,version TEXT,state TEXT,
                remote_name TEXT DEFAULT '',retry_at REAL DEFAULT 0,attempts INTEGER DEFAULT 0,updated REAL DEFAULT 0,
                result_json TEXT DEFAULT '',error_code TEXT DEFAULT '',input_tokens INTEGER,output_tokens INTEGER,estimated_tokens INTEGER,
                PRIMARY KEY(clip_id,digest,version))''')
            poor={'titles':['Título recomendado número um','Alternativa contextual','Terceiro título bom'],
              'best_title_index':0,'caption':'Legenda factual','hashtags':['#Games','#Live','#Clipes','#Reacao','#Momento'],
              'quality_score':68,'engagement_score':70,'start_seconds':2,'end_seconds':60,'cut_incomplete':True,
              'evidence':[{'start_seconds':10,'end_seconds':14,'text':'Evidência observável','confidence':0.95}]}
            q.db.execute("INSERT INTO gemini_work(clip_id,digest,version,state,result_json) VALUES(?,?,?,'DONE',?)",
                (self.ident,clip['digest'],VERSION,json.dumps(poor)))
            q.db.commit()
            with patch.object(ui_api,'context_map',return_value={self.ident:{'context':'missing','caption':'','excerpt':''}}):
                row=ui_api.listing()['clips'][0]
            self.assertTrue(row['audio_ready'])
            self.assertTrue(row['gemini_review_required'])
            self.assertNotEqual(row['context'],'gemini')
            # Existing per-video explicit review and consent still controls enqueue.
            self.assertEqual(ui_api.enqueue(self.ident,self.body)['state'],'QUEUED')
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
        with contextlib.closing(sqlite3.connect(self.source/'next.sqlite3')) as db, db:
            db.execute("UPDATE clips SET title='Trecho da transmissão'")
        row=ui_api.listing()['clips'][0]
        self.assertEqual(row['analysis_state'],'MANUAL')
        self.assertEqual(row['analysis_percent'],100)
        self.assertEqual(row['context'],'missing')
    def test_valid_gemini_overrides_manual_and_exposes_safe_stage_metrics(self):
        from publisher_local.gemini_worker import VERSION,init as init_gemini
        from publisher_local.gemini_api import DEFAULT_MODEL
        self.finish_audio('MANUAL')
        q=Queue(self.home,self.source)
        try:
            clip=q.db.execute('SELECT * FROM clips WHERE id=?',(self.ident,)).fetchone()
            init_gemini(q)
            result={'titles':['O resgate começa na floresta','As pegadas levam até a ponte','A busca muda de direção'],
                'best_title_index':0,'caption':'A busca começa após encontrar pegadas.','description':'A busca começa após encontrar pegadas.','hashtags':['#Games','#Clipes','#Live','#Momento','#Reacao'],
                'quality_score':90,'engagement_score':80,'category':'jogos','main_subject':'resgate','summary':'Pegadas levam à ponte.',
                'start_seconds':1,'end_seconds':30,'cut_incomplete':False,'speaker_distinction':'uncertain',
                'evidence':[{'start_seconds':2,'end_seconds':5,'text':'pegadas na floresta','confidence':0.9},
                    {'start_seconds':28,'end_seconds':30,'text':'busca chega à ponte','confidence':0.9}],
                'continuity_candidate_ids':[],'continuity_confidence':0.0,'continuity_reason':''}
            q.db.execute("INSERT INTO gemini_work(clip_id,digest,version,state,result_json,updated) VALUES(?,?,?,'DONE',?,?)",
                (self.ident,clip['digest'],VERSION,json.dumps(result),time.time()))
            q.db.executemany('''INSERT INTO gemini_events
                (clip_id,digest,version,attempt,stage,model,state,started_at,finished_at,duration_ms,error_code)
                VALUES(?,?,?,?,?,?,?,?,?,?,?)''',[
                (self.ident,clip['digest'],VERSION,1,'UPLOAD',DEFAULT_MODEL,'DONE',100,102,2000,''),
                (self.ident,clip['digest'],VERSION,1,'GENERATION',DEFAULT_MODEL,'DONE',102,107,5000,'')])
            q.db.commit()
        finally:q.db.close()
        row=ui_api.listing()['clips'][0]
        self.assertTrue(row['gemini_ready'])
        self.assertFalse(row['audio_transcript_ready'])
        self.assertTrue(row['review_ready'])
        self.assertEqual(row['analysis_state'],'READY')
        self.assertEqual(row['analysis_percent'],100)
        self.assertEqual(row['context'],'gemini')
        self.assertEqual(row['gemini_model'],DEFAULT_MODEL)
        self.assertEqual(row['gemini_stage'],'COMPLETE')
        self.assertEqual(row['gemini_elapsed'],7000)
        self.assertEqual(row['gemini_metrics']['UPLOAD']['duration_ms'],2000)
        self.assertEqual(row['gemini_metrics']['GENERATION']['duration_ms'],5000)
        serialized=json.dumps(row)
        self.assertNotIn('https://',serialized)
        self.assertNotIn('api_key',serialized)

    def test_running_gemini_stage_reports_elapsed_duration(self):
        from publisher_local.gemini_worker import VERSION,init as init_gemini
        q=Queue(self.home,self.source)
        try:
            clip=q.db.execute('SELECT * FROM clips WHERE id=?',(self.ident,)).fetchone()
            init_gemini(q)
            q.db.execute("INSERT INTO gemini_work(clip_id,digest,version,state,updated) VALUES(?,?,?,'PROCESSING',?)",
                (self.ident,clip['digest'],VERSION,time.time()))
            q.db.execute('''INSERT INTO gemini_events
                (clip_id,digest,version,attempt,stage,model,state,started_at,duration_ms)
                VALUES(?,?,?,1,'FILE_PROCESSING','gemini-3.5-flash-lite','RUNNING',?,1000)''',
                (self.ident,clip['digest'],VERSION,time.time()-4))
            q.db.commit()
        finally:q.db.close()
        row=ui_api.listing()['clips'][0]
        self.assertEqual(row['gemini_stage'],'FILE_PROCESSING')
        self.assertGreaterEqual(row['gemini_metrics']['FILE_PROCESSING']['duration_ms'],3000)
        self.assertGreaterEqual(row['gemini_elapsed'],3000)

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
        with contextlib.closing(sqlite3.connect(self.source/'next.sqlite3')) as db, db:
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
        with contextlib.closing(sqlite3.connect(self.source/'next.sqlite3')) as db, db:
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
        with contextlib.closing(sqlite3.connect(self.source/'next.sqlite3')) as db, db:
            db.execute('CREATE TABLE jobs(state TEXT)')
            db.execute("INSERT INTO jobs VALUES('CAPTURING')")
        with patch.object(ui_api,'context_service_state',return_value='ACTIVE'):
            item=ui_api.listing()['clips'][0]
            self.assertEqual(item['analysis_phase'],'PENDING')
        with contextlib.closing(sqlite3.connect(self.source/'next.sqlite3')) as db, db:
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
        deletion=ui_api.delete_local(self.ident)
        self.assertTrue(deletion['ok'])
        self.assertEqual(deletion['remote_delete_state'],'PENDING')
        self.assertFalse((self.source/'clips'/'video.mp4').exists())
        self.assertEqual(ui_api.listing()['clips'],[])
        q=Queue(self.home,self.source)
        try:
            q.scan()
            self.assertEqual(q.db.execute('SELECT state FROM clips').fetchone()[0],'DELETED')
            self.assertEqual(q.db.execute('SELECT state FROM zernio_submissions').fetchone()[0],'CANCELLED')
        finally:q.db.close()
    def test_delete_removes_only_registered_gallery_copy_and_writes_tombstone(self):
        from publisher_local.export_registry import ensure_schema,register_export,is_deleted
        gallery=Path(self.tmp.name)/'gallery';gallery.mkdir();exported=gallery/'owned.mp4';exported.write_bytes(b'owned export')
        source_db=sqlite3.connect(self.source/'next.sqlite3')
        ensure_schema(source_db);register_export(source_db,self.ident,exported,__import__('hashlib').sha256(b'owned export').hexdigest());source_db.close()
        with patch.dict('os.environ',{'CORTALIVE_EXPORT_DIR':str(gallery)}):
            result=ui_api.delete_local(self.ident)
        self.assertTrue(result['ok']);self.assertTrue(result['managed_gallery_copy_removed']);self.assertFalse(exported.exists())
        source_db=sqlite3.connect(self.source/'next.sqlite3')
        try:self.assertTrue(is_deleted(source_db,self.ident))
        finally:source_db.close()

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
        with contextlib.closing(sqlite3.connect(self.source/'next.sqlite3')) as db, db:
            db.execute('DELETE FROM clips WHERE id=?',(self.ident,))
        self.assertEqual(ui_api.listing()['clips'],[])
    def test_delete_review_persists_hybrid_tombstone_before_sync(self):
        ui_api.delete_local(self.ident)
        from publisher_local.hybrid_sync import HybridOutbox
        outbox=HybridOutbox(self.home/'queue.sqlite3')
        try:
            pending=outbox.pending(now=time.time()+1)
            self.assertEqual([row['action'] for row in pending],['DELETE'])
            self.assertEqual(pending[0]['clip_id'],self.ident)
        finally:outbox.close()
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

    def test_model_switch_keeps_quota_request_counters_for_each_model(self):
        from publisher_local import gemini_api,gemini_worker
        gemini_api.save_settings({'api_key':'TEST_KEY_NOT_REAL_012345678901234567890','model':'gemini-3.5-flash-lite',
          'enabled':False,'free_project_confirmed':True,'google_media_consent':True,
          'rpm':5,'tpm':250000,'rpd':20,'quota_confirmed':True},self.home)
        q=Queue(self.home,self.source)
        try:
            gemini_worker.init(q);q.db.execute('DELETE FROM gemini_requests')
            q.db.executemany('INSERT INTO gemini_requests(at,model,estimate,clip_id) VALUES(?,?,?,?)',[
              (time.time(),'gemini-2.5-flash-lite',111,'legacy'),(time.time(),'gemini-3.5-flash-lite',222,'current')])
            q.db.commit()
            before=ui_api.gemini_status()['usage_by_model']
            self.assertEqual(before['gemini-2.5-flash-lite']['tpm_reserved'],111)
            self.assertEqual(before['gemini-3.5-flash-lite']['tpm_reserved'],222)
            gemini_api.save_settings({'api_key':'','model':'gemini-3.8-flash','enabled':False,
              'free_project_confirmed':True,'google_media_consent':True,'rpm':None,'tpm':None,'rpd':None},self.home)
            after=ui_api.gemini_status()['usage_by_model']
            self.assertEqual(after['gemini-2.5-flash-lite']['tpm_reserved'],111)
            self.assertEqual(after['gemini-3.5-flash-lite']['tpm_reserved'],222)
            self.assertEqual(after['gemini-3.8-flash']['tpm_reserved'],0)
        finally:q.db.close()

    def test_gemini_connection_test_reports_listing_without_generating(self):
        from publisher_local import gemini_api
        status={'configured':True,'model':'gemini-3.5-flash-lite','enabled':False,
          'free_project_confirmed':False,'google_media_consent':False,
          'quota':{'rpm':None,'tpm':None,'rpd':None,'source':'unknown'},'generation_eligible':False}
        with patch.object(gemini_api,'public_status',return_value=status), \
             patch.object(gemini_api,'list_models',return_value={'models':['gemini-3.5-flash-lite'],'compatible':True}), \
             patch.object(gemini_api,'generate_content') as generation:
            result=ui_api.gemini_test()
        self.assertEqual(result['stage'],'listModels')
        self.assertFalse(result['generation_attempted'])
        self.assertFalse(result['generation_eligible'])
        self.assertTrue(result['compatible'])
        generation.assert_not_called()

    def test_gemini_retry_is_current_unsubmitted_and_preserves_clip_fields(self):
        from publisher_local import gemini_api,gemini_worker
        q=Queue(self.home,self.source)
        try:
            gemini_worker.init(q)
            clip=q.db.execute('SELECT * FROM clips WHERE id=?',(self.ident,)).fetchone()
            q.db.execute("INSERT INTO gemini_work(clip_id,digest,version,state,remote_name,attempts,updated,error_code) VALUES(?,?,?,'FAILED','files/missing',1,100,'REMOTE_FILE_NOT_FOUND')",
                (self.ident,clip['digest'],gemini_worker.VERSION))
            q.db.commit()
            gemini_api.save_settings({'api_key':'TEST_KEY_NOT_REAL_012345678901234567890','model':'gemini-3.5-flash-lite','enabled':True,
                'free_project_confirmed':True,'google_media_consent':True,'rpm':10,'tpm':250000,'rpd':20,'quota_confirmed':True},self.home)
            with patch.object(gemini_api,'list_files',return_value=[]):result=ui_api.retry_gemini(self.ident)
            self.assertEqual(result['state'],'RETRY_WAIT')
            row=q.db.execute('SELECT state,remote_name,attempts,retry_at FROM gemini_work WHERE clip_id=?',(self.ident,)).fetchone()
            self.assertEqual((row['state'],row['remote_name'],row['attempts']),('RETRY_WAIT','',1))
            self.assertGreater(row['retry_at'],time.time())
            after=q.db.execute('SELECT state,caption FROM clips WHERE id=?',(self.ident,)).fetchone()
            self.assertEqual((after['state'],after['caption']),(clip['state'],clip['caption']))
        finally:q.db.close()

    def test_unknown_not_found_is_never_offered_as_a_blind_retry(self):
        from publisher_local import gemini_worker
        q=Queue(self.home,self.source)
        try:
            gemini_worker.init(q);clip=q.db.execute('SELECT * FROM clips WHERE id=?',(self.ident,)).fetchone()
            q.db.execute("INSERT INTO gemini_work(clip_id,digest,version,state,attempts,updated,error_code) VALUES(?,?,?,'FAILED',1,100,'NOT_FOUND')",
                (self.ident,clip['digest'],gemini_worker.VERSION));q.db.commit()
            analysis=ui_api.listing()['clips'][0]['gemini_analysis']
            self.assertFalse(analysis['can_retry'])
            self.assertIn('404',analysis['message'])
            with self.assertRaisesRegex(ValueError,'404'):
                ui_api.retry_gemini(self.ident)
        finally:q.db.close()

    def test_legacy_404_retry_requires_recorded_old_model_and_verified_new_model(self):
        from publisher_local import gemini_api,gemini_worker
        q=Queue(self.home,self.source)
        try:
            gemini_worker.init(q)
            clip=q.db.execute('SELECT * FROM clips WHERE id=?',(self.ident,)).fetchone()
            q.db.execute("INSERT INTO gemini_work(clip_id,digest,version,state,attempts,updated,error_code) VALUES(?,?,?,'FAILED',1,100,'NOT_FOUND')",
                (self.ident,clip['digest'],gemini_worker.VERSION))
            q.db.execute("INSERT INTO gemini_requests(at,model,estimate,clip_id) VALUES(100,'gemini-2.5-flash-lite',96000,?)",(self.ident,))
            q.db.commit()
            gemini_api.save_settings({'api_key':'TEST_KEY_NOT_REAL_012345678901234567890','model':'gemini-3.5-flash-lite','enabled':True,
                'free_project_confirmed':True,'google_media_consent':True,'rpm':10,'tpm':250000,'rpd':20,'quota_confirmed':True},self.home)
            self.assertTrue(ui_api.legacy_gemini_retry(q.db,self.ident,'NOT_FOUND'))
            with patch.object(gemini_api,'list_models',return_value={'selected_model_available':False}):
                with self.assertRaisesRegex(ValueError,'modelo'):ui_api.retry_gemini(self.ident)
            with patch.object(gemini_api,'list_models',return_value={'selected_model_available':True}):
                self.assertEqual(ui_api.retry_gemini(self.ident)['state'],'RETRY_WAIT')
            self.assertEqual(q.db.execute('SELECT state,attempts FROM gemini_work').fetchone()[:],('RETRY_WAIT',1))
            self.assertEqual(q.db.execute('SELECT COUNT(*) FROM gemini_requests').fetchone()[0],1)
        finally:q.db.close()

    def test_gemini_generation_404_is_not_retryable(self):
        from publisher_local import gemini_api,gemini_worker
        q=Queue(self.home,self.source)
        try:
            gemini_worker.init(q);clip=q.db.execute('SELECT * FROM clips WHERE id=?',(self.ident,)).fetchone()
            q.db.execute("INSERT INTO gemini_work(clip_id,digest,version,state,attempts,updated,error_code) VALUES(?,?,?,'FAILED',1,100,'GENERATION_RESOURCE_NOT_FOUND')",
                (self.ident,clip['digest'],gemini_worker.VERSION));q.db.commit()
            with patch.object(gemini_api,'list_files') as list_files:
                with self.assertRaisesRegex(ValueError,'generateContent|404|recurso'):
                    ui_api.retry_gemini(self.ident)
                list_files.assert_not_called()
            self.assertEqual(q.db.execute('SELECT state,attempts FROM gemini_work').fetchone()[:],('FAILED',1))
        finally:q.db.close()

if __name__=='__main__':unittest.main()
