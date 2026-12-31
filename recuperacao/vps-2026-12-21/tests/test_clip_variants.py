from contextlib import closing
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch
from core import clip_variants as v
from core import engine as e
from core import render_queue_v28 as q


class AutomaticVariantTests(unittest.TestCase):
    def test_request_is_idempotent_and_alternate_is_not_primary(self):
        import json
        with TemporaryDirectory() as d,patch.object(e,'DATA',Path(d)),patch.object(e,'DB',Path(d)/'db.sqlite'):
            jid='a'*32; cid='b'*32
            raw=Path(d)/'sessions'/jid/'connection_01'/'seg_000000.ts'
            raw.parent.mkdir(parents=True); raw.write_bytes(b'source')
            st=raw.stat()
            manifest={'job_id':jid,'offset':0.,'duration':29.,'files':[{'path':str(raw),'size':st.st_size,'mtime_ns':st.st_mtime_ns}]}
            with closing(e.db()) as conn,conn:
                conn.execute("INSERT INTO clips(id,job_id,filename,title,score,duration,created,source_platform) VALUES(?,?,?,?,?,?,?,?)",
                             (cid,jid,cid+'.mp4','Original',88,29,0,'kick'))
                conn.execute("INSERT INTO clip_originals VALUES (?,?)",(cid,json.dumps(manifest)))
            with patch.object(q,'_enqueue',return_value=True) as enq:
                ident=e.request_clip_edit(cid,'variacao_reacao')
                self.assertEqual(e.request_clip_edit(cid,'variacao_reacao'),ident)
                enq.assert_called_once()
                self.assertEqual(enq.call_args.args[0],20)
            rows=e.qry('SELECT mode,state,parent_id FROM clip_edits')
            self.assertEqual(rows,[{'mode':'variacao_reacao','state':'pending','parent_id':cid}])
            self.assertEqual(e.qry('SELECT id FROM clips'),[{'id':cid}])
            self.assertEqual(set(e.clip_tools(cid)['variation_modes']),set(v.REQUESTED))
            self.assertTrue(e.clip_tools(cid)['original_available'])

    def test_recovery_queues_requested_variant_and_preserves_manual_priority(self):
        window=({'offset':0.,'duration':29.},[Path('source.ts')])
        engine=SimpleNamespace(qry=Mock(side_effect=lambda sql,*args:
            [{'id':'alt'}] if 'ORDER BY created LIMIT 3' in sql else
            {'id':'alt','mode':'variacao_reacao','job_id':'job','parent_id':'main'} if 'id=?' in sql else []),
            original_window=lambda cid:window)
        with patch.object(q,'_heap',[]),patch.object(q,'_current',{'kind':None}),patch.object(q,'_enqueue',return_value=True) as enq:
            q.recover_edits(engine)
        enq.assert_called_once()
        self.assertEqual(enq.call_args.args[0],20)
        self.assertEqual(enq.call_args.args[1],'variant:alt')
        self.assertEqual(enq.call_args.args[2][0],'variant')

    def test_legacy_automatic_variant_is_not_requeued(self):
        engine=SimpleNamespace(qry=lambda *a:{'id':'alt','mode':'auto_reacao','job_id':'job','parent_id':'main'},
            original_window=lambda cid:({'offset':0.,'duration':29.},[Path('source.ts')]))
        with patch.object(q,'_enqueue') as enq:
            self.assertFalse(q.enqueue_edit(engine,'alt'))
            enq.assert_not_called()

    def test_variant_fail_closed_if_source_missing(self):
        eng=SimpleNamespace(
            qry=lambda *a:{'id':'alt','mode':'variacao_reacao','job_id':'job','parent_id':'main'},
            original_window=lambda cid:None,exe=Mock(return_value=1))
        with patch.object(q,'_enqueue') as enqueue:
            self.assertFalse(q.enqueue_edit(eng,'alt'))
        enqueue.assert_not_called()
        self.assertIn("state='error'",eng.exe.call_args.args[0])

    def test_timestamped_speech_filters_invalid_rows_and_reuses_only_exact_window(self):
        self.assertEqual(v.speech_lines([(0.,1.,'Olá'),(2.,21.,'Outra parte'),None,('0',1.,'Inválida')],10),[(0.,1.,'Olá')])

    def test_ffmpeg_styles_have_meaningfully_distinct_output(self):
        results=[]
        for mode in (None,*v.MODES):
            graph=v.style_graph('[0:v]null[out]',mode)
            command=['ffmpeg','-v','error','-filter_complex_threads','1','-f','lavfi','-i','testsrc2=size=160x90:rate=12',
                     '-filter_complex',graph,'-map','[out]','-frames:v','1','-f','md5','-']
            try:results.append(subprocess.check_output(command,timeout=15))
            except FileNotFoundError:self.skipTest('FFmpeg unavailable')
        self.assertEqual(len(set(results)),4)

    def test_pending_manual_and_primary_preempt_variant(self):
        for kind in ('manual','auto','edit'):
            with patch.object(q,'_heap',[(0,0,(kind,'job','id',(),0,30,0))]),patch.object(q,'_retry_at',{}):
                self.assertTrue(q.variant_should_yield())
        with patch.object(q,'_heap',[(20,0,('variant','job','id',(),0,30,0))]),patch.object(q,'_retry_at',{}):
            self.assertFalse(q.variant_should_yield())
