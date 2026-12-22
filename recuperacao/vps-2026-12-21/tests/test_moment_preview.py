from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase,mock
from core import moment_preview as p, render_queue_v28 as q, context_v27 as c

class MomentPreviewTest(TestCase):
    def test_two_ready_previews_consider_visual_quality_and_a_clear_result(self):
        opts=[{'prior':94},{'prior':88}]
        signals={0:{'hook':(.6,.02,.05),'end':(.5,.03,.4)},1:{'hook':(1.,.50,.75),'end':(1.,.25,.70)}}
        words={(0,'hook'):'ahn tipo mano né, então ele', (0,'end'):'porque não sei mas',
               (1,'hook'):'Olha como assim a partida virou agora',
               (1,'end'):'Ele ganhou a rodada e conseguiu o resultado'}
        best,ranks=p.decide(opts,signals,words)
        self.assertEqual(best,1)
        self.assertGreater(ranks[1],ranks[0])
        self.assertEqual(opts[1]['prior'],88)
        self.assertEqual(p.decide(opts,{0:signals[0]},words),(0,{}))

    def test_same_camera_active_not_assumed_speech(self):
        frame=bytes(range(30,230))*(p.PIXELS//200)+bytes(range(30,30+p.PIXELS%200))
        self.assertEqual(p.visual(frame*4),(1.,0.))
        self.assertEqual(p.visual(bytes(p.PIXELS*4)),(0.,0.))

    def test_sampling_uses_exact_boundaries(self):
        with TemporaryDirectory() as td:
            a=Path(td)/'a.ts';b=Path(td)/'b.ts'
            a.touch();b.touch()
            source=[{'path':str(a),'dur':15,'connection':'one'},{'path':str(b),'dur':15,'connection':'one'}]
            seen=dict(p.points(source,12,27,18))
            self.assertEqual([(Path(x[0]).name,x[1],x[2]) for x in seen['hook']],[('a.ts',12.0,3.0),('b.ts',0.0,3.0)])
            self.assertEqual([(Path(x[0]).name,x[1],x[2]) for x in seen['end']],[('b.ts',5.0,7.0)])

    def test_inspects_only_eligible_notes_and_enqueues_one_context_source(self):
        @contextmanager
        def resource(*args,**kw):
            yield
        a=('auto','jid','cid',(Path('a'),),0.,45.,94.)
        b=('auto','jid','cid',(Path('b'),),0.,55.,89.)
        low=('auto','jid','cid',(Path('c'),),0.,40.,84.)
        e=SimpleNamespace(job_min_score=lambda x:85,DATA=Path('/tmp'))
        key=q._task_key(a)
        with mock.patch.dict(q._preview_options,{key:[{'task':a},{'task':low},{'task':b}]}), \
             mock.patch.object(q,'heavy_work_slot',resource), \
             mock.patch.object(q,'manual_pending',return_value=False), \
             mock.patch.object(q,'_persist_auto_candidate',return_value=True) as persist, \
             mock.patch.object(q,'_append_render_event'), \
             mock.patch.object(q,'_enqueue_hybrid_source') as send, \
             mock.patch.object(p,'choose',return_value=(1,{0:0.,1:5.},True)) as pick:
            self.assertEqual(q._compare_before_encoding(e,a,lambda *args:None),b)
            self.assertEqual([o['task'][-1] for o in pick.call_args.args[0]],[94,89])
            persist.assert_called_once_with(e,b,'prévia selecionada',refresh_identity=True)
            send.assert_called_once_with(e,'cid','jid',*b[3:])
