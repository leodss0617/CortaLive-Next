import unittest
from unittest.mock import patch

from core import layout_v3


class ReactionLayoutTests(unittest.TestCase):
    def graph(self, side, x, y, width, height):
        camera = (side, x + width / 2, y + height / 2, x, y, width, height)
        with patch.object(layout_v3, 'video_size', return_value=(1920, 1080)), \
             patch('pathlib.Path.is_file', return_value=True):
            return layout_v3.filter_graph('reaction.mp4', camera=camera,
                                          with_logo=True, layout_mode='reaction')

    def test_reaction_left_top_right_top_and_lower_side_use_fixed_panels(self):
        for side, box in (
            ('left', (.02, .04, .28, .30)),
            ('right', (.70, .05, .28, .30)),
            ('right', (.70, .58, .28, .30)),
        ):
            with self.subTest(side=side, box=box):
                graph = self.graph(side, *box)
                self.assertIn('scale=720:486:', graph)
                self.assertIn('scale=-2:154:', graph)
                self.assertIn('pad=720:154:(ow-iw)/2:0', graph)
                self.assertIn('force_original_aspect_ratio=decrease:flags=lanczos', graph)
                self.assertIn('pad=720:640:', graph)
                self.assertIn('pad=720:640:', graph)
                self.assertIn('[top][brandstrip][bottom]vstack=inputs=3[pre]', graph)
                self.assertNotIn('adaptive', graph)
                self.assertNotIn('boxblur', graph)

    def test_reaction_preserves_16_by_9_lower_frame_without_crop(self):
        graph = self.graph('left', .02, .04, .28, .30)
        self.assertNotIn('[game]crop=', graph)
        self.assertNotIn('crop=1216:1080', graph)
        self.assertIn('color=0x101010', graph)


class SingleCameraLayoutTests(unittest.TestCase):
    def graph(self, tracks=None):
        with patch.object(layout_v3, 'video_size', return_value=(1920, 1080)), \
             patch('pathlib.Path.is_file', return_value=True), \
             patch.object(layout_v3, '_adaptive_crop_positions', return_value=[(0, 352)]):
            return layout_v3.filter_graph('camera.mp4', with_logo=True,
                                          layout_mode='single', focus_tracks=tracks or [])

    def test_single_camera_has_no_panel_split_and_follows_face_left_or_right(self):
        for x in (.18, .50, .82):
            with self.subTest(face_x=x):
                graph = self.graph([(0, x, .40, .18, .26), (4, x, .40, .18, .26)])
                self.assertIn('scale=720:1280:flags=lanczos', graph)
                self.assertNotIn('vstack', graph)
                self.assertNotIn('brandstrip', graph)
                self.assertIn('crop=608:1080:', graph)
                self.assertIn('if(lt(t,', graph)

    def test_single_camera_uses_stable_center_without_confident_face(self):
        graph = self.graph(None)
        self.assertIn('crop=608:1080:', graph)
        self.assertNotIn('if(lt(t,', graph)
        self.assertNotIn('vstack', graph)

    def test_uncertain_saliency_cannot_pull_single_camera_far_from_safe_center(self):
        with patch.object(layout_v3, 'video_size', return_value=(1920, 1080)), \
             patch('pathlib.Path.is_file', return_value=True), \
             patch.object(layout_v3, '_adaptive_crop_positions',
                          return_value=[(0, 0), (2, 1312)]):
            graph = layout_v3.filter_graph('camera.mp4', layout_mode='single')
        # Full valid crop range is 0..1312; no-face pans stay within center +/-104.
        self.assertIn('if(lt(t,', graph)
        self.assertIn('552', graph)
        self.assertIn('604', graph)
        self.assertNotIn("'0'", graph)
        self.assertNotIn("'1312'", graph)

    def test_single_mode_saliency_samples_the_requested_cut_start(self):
        with patch.object(layout_v3, 'video_size', return_value=(1920, 1080)), \
             patch.object(layout_v3, '_adaptive_crop_positions', return_value=[(0, 656)]) as analyze:
            layout_v3.filter_graph('camera.mp4', layout_mode='single',focus_tracks=[],
                                   duration=12,start=37)
        analyze.assert_called_once_with('camera.mp4', None, 1920, 1080, 608, start=37)

    def test_logo_stays_fixed_at_upper_right_for_both_face_sides(self):
        left_face = self.graph([(0, .12, .4, .2, .3)])
        right_face = self.graph([(0, .88, .4, .2, .3)])
        self.assertIn('overlay=W-w-22:22', left_face)
        self.assertIn('overlay=W-w-22:22', right_face)
        self.assertIn('overlay=29:H-h-29', left_face)
        self.assertIn('overlay=29:H-h-29', right_face)


class LayoutClassificationTests(unittest.TestCase):
    def test_two_of_three_stable_webcam_windows_select_reaction(self):
        box = ('right', .86, .22, .74, .08, .24, .28)
        with patch.object(layout_v3, 'video_size', return_value=(1920, 1080)), \
             patch('core.webcam_rect_v27.detect', side_effect=[box, None, box]), \
             patch('core.camera_single.camera_face_confidence', return_value=5/7), \
             patch.object(layout_v3, 'detect_primary_faces', return_value=[]):
            mode, camera, confidence, tracks = layout_v3.classify_layout(
                'live.mp4', duration=60)
        self.assertEqual(mode, 'reaction')
        self.assertEqual(camera[0], 'right')
        self.assertGreaterEqual(confidence, 2 / 3)
        self.assertEqual(tracks, [])

    def test_stable_tall_ui_rectangle_in_full_camera_is_not_a_webcam(self):
        # Reproduces a stable 1.25:1 detected rectangle from a monitor prop.
        pseudo_camera = ('left', .215, .366, .108, .214, .216, .305)
        with patch.object(layout_v3, 'video_size', return_value=(1920, 1080)), \
             patch('core.webcam_rect_v27.detect', return_value=pseudo_camera), \
             patch.object(layout_v3, 'detect_primary_faces', return_value=[]):
            mode, camera, confidence, tracks = layout_v3.classify_layout(
                'full-camera.mp4', duration=60)
        self.assertEqual(mode, 'single')
        self.assertIsNone(camera)

    def test_empty_webcam_consensus_falls_back_to_single_camera(self):
        box = ('left', .12, .23, 0., .1, .24, .27)
        with patch.object(layout_v3, 'video_size', return_value=(1920, 1080)), \
             patch('core.webcam_rect_v27.detect', side_effect=[box, box, None]), \
             patch('core.camera_single.camera_face_confidence', return_value=3/7), \
             patch.object(layout_v3, 'detect_primary_faces', return_value=[]) as faces:
            mode, camera, confidence, tracks = layout_v3.classify_layout(
                'empty-chair.mp4', duration=60)
        self.assertEqual(mode, 'single')
        self.assertIsNone(camera)
        self.assertEqual(tracks, [])
        faces.assert_called_once_with('empty-chair.mp4', 0, 60)

    def test_ultra_wide_rectangle_is_not_accepted_as_a_webcam(self):
        bad_box = ('left', .12, .2, 0., .1, .24, .14)
        with patch.object(layout_v3, 'video_size', return_value=(1920, 1080)), \
             patch('core.webcam_rect_v27.detect', return_value=bad_box), \
             patch.object(layout_v3, 'detect_primary_faces', return_value=[]):
            mode, camera, confidence, tracks = layout_v3.classify_layout(
                'full-camera.mp4', duration=60)
        self.assertEqual(mode, 'single')
        self.assertIsNone(camera)

    def test_one_transient_webcam_window_does_not_switch_to_reaction(self):
        box = ('left', .14, .20, .02, .06, .24, .28)
        with patch.object(layout_v3, 'video_size', return_value=(1920, 1080)), \
             patch('core.webcam_rect_v27.detect', side_effect=[box, None, None]), \
             patch.object(layout_v3, 'detect_primary_faces', return_value=[]):
            mode, camera, confidence, tracks = layout_v3.classify_layout(
                'live.mp4', duration=60)
        self.assertEqual(mode, 'single')
        self.assertIsNone(camera)
        self.assertEqual(confidence, 2 / 3)

    def test_confident_full_scene_face_selects_single_camera(self):
        face_tracks = [(0, .28, .42, .15, .24), (4, .32, .41, .15, .24)]
        with patch.object(layout_v3, 'video_size', return_value=(1920, 1080)), \
             patch('core.webcam_rect_v27.detect', return_value=None), \
             patch.object(layout_v3, 'detect_primary_faces', return_value=face_tracks):
            mode, camera, confidence, tracks = layout_v3.classify_layout(
                'live.mp4', duration=30)
        self.assertEqual(mode, 'single')
        self.assertIsNone(camera)
        self.assertGreaterEqual(confidence, .66)
        self.assertEqual(tracks, face_tracks)

    def test_manual_single_mode_never_promotes_an_inset_camera(self):
        box = ('right', .86, .22, .74, .08, .24, .28)
        with patch.object(layout_v3, 'video_size', return_value=(1920, 1080)), \
             patch('core.webcam_rect_v27.detect', return_value=box), \
             patch.object(layout_v3, 'detect_primary_faces', return_value=[]):
            mode, camera, confidence, tracks = layout_v3.classify_layout(
                'live.mp4', requested='single', duration=30)
        self.assertEqual(mode, 'single')
        self.assertIsNone(camera)
        self.assertEqual(confidence, 1.0)


if __name__ == '__main__':
    unittest.main()
