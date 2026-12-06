import sys
import unittest
from unittest.mock import patch

from core import dynamic_layout, engine
from core.heavy_work import WorkUnavailable


class IntelligentRuntimeTests(unittest.TestCase):
    def test_later_validated_layouts_still_switch_after_the_fifth(self):
        samples=[]
        for i in range(8):
            mode, camera=('content', ()) if i % 2 == 0 else ('reaction', (.05,.05,.2,.2))
            samples.extend((i*8+offset, mode, (), camera) for offset in (0,4))
        plan=dynamic_layout.stable_plan(samples,64)
        self.assertEqual([s.mode for s in plan], ['content','reaction']*4)
        self.assertEqual(plan[0].start,0)
        self.assertEqual(plan[-1].end,64)
        self.assertTrue(all(a.end == b.start for a,b in zip(plan,plan[1:])))

    def test_scene_signal_only_adjusts_a_verified_layout_transition(self):
        cam=(.05,.05,.2,.2)
        samples=[(0,'content',(),()),(4,'content',(),()),
                 (8,'reaction',(),cam),(12,'reaction',(),cam)]
        plan=dynamic_layout.stable_plan(samples,16,scene_cuts=[2,7,13])
        self.assertEqual([(x.start,x.end,x.mode) for x in plan],
                         [(0,7,'content'),(7,16,'reaction')])
        unchanged=dynamic_layout.stable_plan(samples[:2],16,scene_cuts=[2,7,13])
        self.assertEqual([(x.start,x.end) for x in unchanged],[(0,16)])

    def test_global_webcam_does_not_override_a_confirmed_full_frame_switch(self):
        cam=(.75,.14,.25,.27)
        face=(.43,.29,.18,.30)
        with patch.object(dynamic_layout,'_edge_present',return_value=False):
            self.assertFalse(dynamic_layout.frame_webcam_visible(None,cam,None))
        with patch.object(dynamic_layout,'_edge_present',return_value=True):
            self.assertTrue(dynamic_layout.frame_webcam_visible(None,cam,None))
        self.assertEqual(dynamic_layout.prominent_full_frame_faces([face],cam), (face,))
        self.assertFalse(dynamic_layout.prominent_full_frame_faces([(.83,.20,.06,.10)],cam))

    def test_termux_whisper_fallback_preserves_portuguese_timestamps(self):
        with patch.dict(sys.modules, {'faster_whisper': None}), patch.object(
            engine, '_transcribe_local', create=True, return_value=[(0.2, 1.1, 'Agora deu certo')]) as local:
            self.assertEqual(engine.transcribe('audio.wav'),[(0.2,1.1,'Agora deu certo')])
            local.assert_called_once()

    def test_disabled_transcription_does_not_start_local_model(self):
        with patch.dict(engine.os.environ, {'CORTALIVE_TRANSCRIBE': '0'}), patch.object(
            engine, '_transcribe_local', create=True) as local:
            self.assertEqual(engine.transcribe('audio.wav'),[])
            local.assert_not_called()

    def test_cancellation_propagates_to_render(self):
        with patch.dict(sys.modules, {'faster_whisper': None}), patch.object(
            engine, '_transcribe_local', create=True, side_effect=WorkUnavailable('cancelled')):
            with self.assertRaises(WorkUnavailable):
                engine.transcribe('audio.wav')
