import tempfile,unittest,time
from pathlib import Path
from unittest import mock
from core import context_v27,engine

class ContextV27Tests(unittest.TestCase):
    def test_90_seconds_exact_center(self):
        self.assertEqual(context_v27.window(125,200,45),(80,170))
    def test_120_and_150_seconds_exact_center(self):
        self.assertEqual(context_v27.window(125,210,60),(65,185))
        self.assertEqual(context_v27.window(125,210,75),(50,200))
    def test_early_mark_compensates_when_history_is_impossible(self):
        self.assertEqual(context_v27.window(15,200,45),(0,90))
        self.assertEqual(context_v27.window(15,200,75),(0,150))
    def test_waits_for_real_future_video(self):
        self.assertIsNone(context_v27.planned_half(100,144,[],continuation=lambda s,t:False))
        self.assertEqual(context_v27.planned_half(100,145,[],continuation=lambda s,t:False),45)
        self.assertIsNone(context_v27.planned_half(100,159,[],continuation=lambda s,t:True))
        self.assertEqual(context_v27.planned_half(100,160,[],continuation=lambda s,t:t<160),60)
        self.assertIsNone(context_v27.planned_half(100,174,[],continuation=lambda s,t:True))
        self.assertEqual(context_v27.planned_half(100,175,[],continuation=lambda s,t:True),75)
    def test_early_mark_requires_90s_of_future_for_full_clip(self):
        self.assertIsNone(context_v27.planned_half(10,85,[],continuation=lambda s,t:False))
        self.assertEqual(context_v27.planned_half(10,90,[],continuation=lambda s,t:False),45)
    def test_segment_slice_preserves_precise_center(self):
        with tempfile.TemporaryDirectory() as td:
            segments=[]
            for i in range(12):
                p=Path(td)/f"{i}.ts";p.write_bytes(b"test")
                segments.append({'path':str(p),'dur':20,'score':90})
            selected=context_v27.clip_slice(segments,120,240,75)
            self.assertEqual(round(selected[1],3),5)
            self.assertEqual(selected[2],150)
            self.assertEqual(len(selected[0]),8)
    def test_manual_mark_waits_and_then_renders_90s(self):
        with tempfile.TemporaryDirectory() as td:
            old_data,old_db=engine.DATA,engine.DB
            engine.DATA=Path(td);engine.DB=Path(td)/"test.sqlite"
            try:
                jid=engine.create('https://kick.com/example')['id']
                engine.logjob(jid,'CAPTURING','capturando',7,120)
                mark=engine.mark_moment(jid)
                segments=[]
                for i in range(11):
                    p=Path(td)/f"{i:02d}.ts";p.write_bytes(b"x"*4096)
                    segments.append({'path':str(p),'dur':20,'score':70})
                with mock.patch('core.context_v27.appears_unfinished',return_value=False),\
                     mock.patch.object(engine,'render_clip',return_value='clipid') as rendered:
                    engine.render_pending_marks(jid,segments[:8])
                    self.assertEqual(engine.qry('SELECT status FROM marks WHERE id=?',(mark['id'],),True)['status'],'pending')
                    engine.render_pending_marks(jid,segments)
                    self.assertAlmostEqual(rendered.call_args.kwargs['seconds'],90,places=2)
                    self.assertTrue(rendered.call_args.kwargs['manual'])
                    self.assertEqual(engine.qry('SELECT status FROM marks WHERE id=?',(mark['id'],),True)['status'],'done')
            finally:
                engine.DATA,engine.DB=old_data,old_db
    def test_automatic_high_confidence_90s(self):
        with tempfile.TemporaryDirectory() as td:
            old_data,old_db=engine.DATA,engine.DB
            engine.DATA=Path(td);engine.DB=Path(td)/"test.sqlite"
            try:
                jid=engine.create('https://kick.com/example')['id']
                segs=[]
                for i in range(10):
                    p=Path(td)/f"{i:02d}.ts";p.write_bytes(b"x"*8192)
                    segs.append({'path':str(p),'dur':20.,'score':90.})
                with mock.patch('core.context_v27.appears_unfinished',return_value=False),\
                     mock.patch.object(engine,'render_clip',return_value='autoid') as rendered:
                    anchor=engine.render_automatic_candidates(jid,segs,set(),-999)
                    self.assertGreaterEqual(anchor,45)
                    self.assertAlmostEqual(rendered.call_args.kwargs['seconds'],90,places=2)
                    self.assertFalse(rendered.call_args.kwargs['manual'])
            finally:
                engine.DATA,engine.DB=old_data,old_db

if __name__=='__main__':unittest.main()
