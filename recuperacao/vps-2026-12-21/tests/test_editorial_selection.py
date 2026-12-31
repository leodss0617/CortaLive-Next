from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, mock
from core import context_v27 as c, render_queue_v28 as q


class EditorialSelectionTests(TestCase):
    def make(self, root, scores):
        parts=[]
        for i, score in enumerate(scores):
            p=root/f'{i}.ts'
            p.touch()
            parts.append({'path':str(p),'dur':20.,'score':score,'connection':'connection_01'})
        return parts

    def test_sustained_highlight_beats_isolated_peak_without_forging_score(self):
        s=[{'score':x,'connection':'a'} for x in (55,99,56,89,91,90)]
        with mock.patch.object(c,'quiet_fraction',return_value=.1):
            self.assertGreater(c.rank_moment(s,4,91,30,100),c.rank_moment(s,1,99,5,65))
        for n in (False,float('inf'),float('nan'),None,'99',101,84.99,0):
            with self.subTest(n=n):
                self.assertFalse(c.score_at_least(n,85))
        self.assertTrue(c.score_at_least(85,85))

    def test_keeps_start_and_includes_end_of_real_selected_moment(self):
        with TemporaryDirectory() as tmp, ExitStack() as stack:
            s=self.make(Path(tmp),(0,85,96,94,89,23,0))
            e=SimpleNamespace(DATA=Path(tmp),qry=lambda *a: {'covered':None} if 'max(sequence_start' in a[0] else [],job_min_score=lambda x:85)
            stack.enter_context(mock.patch.object(q,'_engine',e))
            for name, ret in {'_read_story_resume':None,'_save_story_resume':None,'_persist_auto_candidate':True,
                              '_enqueue_hybrid_source':None,'fresh_source':True}.items():
                stack.enter_context(mock.patch.object(q,name,return_value=ret))
            stack.enter_context(mock.patch.object(c,'quiet_fraction',return_value=.10))
            def plan(items,anchor,total,final,**kw):
                right=64. if anchor==30. else 90.
                left=anchor-12.
                return (*c.story_slice(items,left,right),left,right,False)
            stack.enter_context(mock.patch.object(c,'plan_story',side_effect=plan))
            send=stack.enter_context(mock.patch.object(q,'_enqueue',return_value=True))
            self.assertEqual(q.schedule('sample',s,set(),-999),90.)
            task=send.call_args.args[2]
            self.assertEqual(task[-1],96.)
            self.assertEqual(task[4:6],(18.,72.))
            self.assertIn(Path(s[2]['path']),task[3])

    def test_floor_never_relaxed_and_resume_obeys_current_floor(self):
        with TemporaryDirectory() as tmp, ExitStack() as stack:
            s=self.make(Path(tmp),(0,84,84,83))
            e=SimpleNamespace(DATA=Path(tmp),qry=lambda *a: {'covered':None} if 'max(sequence_start' in a[0] else [],job_min_score=lambda x:85)
            marker=('story_resume',40.,84.);centers={marker}
            stack.enter_context(mock.patch.object(q,'_engine',e))
            save=stack.enter_context(mock.patch.object(q,'_save_story_resume'))
            send=stack.enter_context(mock.patch.object(q,'_enqueue'))
            self.assertEqual(q.schedule('sample',s,centers,-999),-999)
            save.assert_called_once_with(e,'sample',None)
            send.assert_not_called()

    def test_verified_engagement_only_rejects_below_exact_minimum(self):
        v={'titles':['Uma reação na bancada','Uma surpresa durante a partida','A virada no fim da partida'],
           'caption':'Resumo do momento','hashtags':['#live','#clip','#react','#game','#fim'],
           'description':'A reação após a virada','best_title_index':0,'quality_score':90,
           'engagement_score':84,'start_seconds':3,'end_seconds':35,'category':'live',
           'main_subject':'jogo','summary':'A partida termina','cut_incomplete':False,'continuity_candidate_ids':[],
           'continuity_confidence':0.,'continuity_reason':'Não observado','speaker_distinction':'uncertain',
           'evidence':[{'start_seconds':4,'end_seconds':7,'confidence':.9,'text':'Começa a reação'},
                       {'start_seconds':31,'end_seconds':34,'confidence':.91,'text':'A reação termina'}]}
        with self.assertRaises(c.EditorialSkip):
            c.check_review_moment(v,65,88,85)
        c.check_review_moment(v,65,88,84)
        c.check_review_moment(dict(v,evidence=[]),65,88,85)
        c.check_review_moment(None,65,88,85)
        c.check_review_moment(dict(v,cut_incomplete=True),65,88,85)
