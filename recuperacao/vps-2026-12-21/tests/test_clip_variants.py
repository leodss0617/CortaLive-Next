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
    def test_reserve_is_idempotent_and_alternates_do_not_enter_clips(self):
        with TemporaryDirectory() as d,patch.object(e,'DATA',Path(d)),patch.object(e,'DB',Path(d)/'db.sqlite'):
            with closing(e.db()) as conn,conn:
                conn.execute("INSERT INTO clips(id,job_id,filename,title,score,duration,created) VALUES(?,?,?,?,?,?,?)",
                             ('main','job','main.mp4','Original',88,27,0))
                v.seed(conn,'main','job',5)
                v.seed(conn,'main','job',6)
            rows=e.qry('SELECT mode,state,parent_id FROM clip_edits')
            self.assertEqual({r['mode'] for r in rows},set(v.MODES))
            self.assertEqual(len(rows),3)
            self.assertEqual(e.qry('SELECT id FROM clips'),[{'id':'main'}])
            self.assertEqual(v.summary(rows),{'expected':4,'ready':1,'pending':3,'errors':0})
            self.assertEqual(e.clip_tools('main')['automatic_variants']['expected'],4)

    def test_recovery_queues_one_variant_after_manual_and_uses_lower_priority(self):
        window=({'offset':0.,'duration':29.},[Path('source.ts')])
        engine=SimpleNamespace(qry=Mock(side_effect=lambda sql,*args:
            [{'id':'alt'}] if 'ORDER BY created,id LIMIT 1' in sql else
            {'id':'alt','mode':'auto_reacao','job_id':'job','parent_id':'main'} if 'id=?' in sql else []),
            original_window=lambda cid:window)
        with patch.object(q,'_heap',[]),patch.object(q,'_current',{'kind':None}),patch.object(q,'_enqueue',return_value=True) as enq:
            q.recover_edits(engine)
        enq.assert_called_once()
        self.assertEqual(enq.call_args.args[0],20)
        self.assertEqual(enq.call_args.args[1],'variant:alt')
        self.assertEqual(enq.call_args.args[2][0],'variant')

    def test_variant_fail_closed_if_source_missing(self):
        eng=SimpleNamespace(
            qry=lambda *a:{'id':'alt','mode':'auto_reacao','job_id':'job','parent_id':'main'},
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
