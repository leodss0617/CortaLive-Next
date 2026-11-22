import unittest
from unittest.mock import patch

import cv2
import numpy as np

from core import webcam_rect_v27
from core.engine import automatic_camera_for_render
from core.camera_single import camera_face_confidence


class AdaptiveCameraTests(unittest.TestCase):
    def test_150_second_clip_is_sampled_at_seven_evenly_spaced_windows(self):
        box = ('left', .05, .1, .3, .4)
        with patch.object(webcam_rect_v27, '_detect_sample', return_value=box) as detect:
            result = webcam_rect_v27.detect('clip.mkv', start=5, duration=150)
        self.assertIsNotNone(result)
        self.assertEqual(detect.call_count, 7)
        starts = [call.args[1] for call in detect.call_args_list]
        self.assertEqual(starts[0], 5)
        self.assertEqual(starts[-1], 145)
        self.assertTrue(all(b > a for a, b in zip(starts, starts[1:])))

    def test_persistent_webcam_reposition_is_not_reused_as_a_stale_crop(self):
        left = ('left', .05, .1, .3, .4)
        right = ('right', .7, .1, .95, .4)
        samples = [left] * 4 + [right] * 3
        with patch.object(webcam_rect_v27, '_detect_sample', side_effect=samples):
            self.assertIsNone(webcam_rect_v27.detect('layout-change.mkv', duration=150))

    def test_empty_webcam_falls_back_to_single_content_tracking(self):
        camera = ('left', .2, .1, .05, .1, .25, .3)
        with patch('core.engine.camera_for_render', return_value=camera), \
             patch('core.camera_single.camera_face_confidence', return_value=.0), \
             patch('core.camera_single.sample_face_profile', return_value=[]), \
             patch('core.camera_single.track_video', return_value=[(0, .5)]) as track:
            box, points = automatic_camera_for_render([], 'empty-chair.mkv', 0, 150)
        self.assertIsNone(box)
        self.assertEqual(points, [(0, .5)])
        track.assert_called_once_with('empty-chair.mkv', 0, 150)

    def test_webcam_present_in_less_than_half_the_cut_does_not_force_reaction(self):
        camera = ('left', .2, .1, .05, .1, .25, .3)
        # 3/7 detections can leave the streamer absent for most of a long cut.
        with patch('core.engine.camera_for_render', return_value=camera), \
             patch('core.camera_single.camera_face_confidence', return_value=3 / 7), \
             patch('core.camera_single.sample_face_profile', return_value=[]), \
             patch('core.camera_single.track_video', return_value=[(0, .5)]) as track:
            box, points = automatic_camera_for_render([], 'mostly-empty.mkv', 0, 150)
        self.assertIsNone(box)
        self.assertEqual(points, [(0, .5)])
        track.assert_called_once_with('mostly-empty.mkv', 0, 150)

    def test_landscape_camera_box_with_impossible_wide_ratio_is_rejected(self):
        box = ('left', .12, .2, 0., .1, .24, .14)
        with patch('core.layout_v3.video_size', return_value=(1920, 1080)), \
             patch('core.webcam_rect_v27.detect', return_value=box):
            from core.engine import camera_for_render
            self.assertIsNone(camera_for_render([], 'bad-box.mkv', duration=30))

    def test_webcam_face_confidence_checks_seven_points_inside_detected_box(self):
        class Capture:
            def __init__(self):
                self.positions = []
            def isOpened(self):
                return True
            def get(self, prop):
                if prop == cv2.CAP_PROP_FRAME_WIDTH:
                    return 100
                if prop == cv2.CAP_PROP_FRAME_HEIGHT:
                    return 100
                return 0
            def set(self, prop, value):
                self.positions.append(value)
            def read(self):
                return True, np.zeros((100, 100, 3), dtype=np.uint8)
            def release(self):
                pass

        class Cascade:
            def empty(self):
                return False
            def detectMultiScale(self, gray, *args, **kwargs):
                self.shape = gray.shape
                return [(1, 1, 12, 12)]

        capture = Capture()
        cascade = Cascade()
        camera = ('right', .8, .25, .7, .1, .25, .3)
        with patch('core.camera_single.resolve_haar_cascade', return_value='cascade.xml'), \
             patch('cv2.VideoCapture', return_value=capture), \
             patch('cv2.CascadeClassifier', return_value=cascade):
            confidence = camera_face_confidence('stream.mkv', camera, 0, 150)

        self.assertEqual(confidence, 1.0)
        self.assertEqual(len(capture.positions), 7)
        self.assertEqual(cascade.shape, (60, 50))
        self.assertGreater(capture.positions[-1], capture.positions[0])

    def test_present_webcam_is_retained_without_channel_specific_coordinates(self):
        camera = ('right', .8, .1, .7, .1, .25, .3)
        with patch('core.engine.camera_for_render', return_value=camera), \
             patch('core.camera_single.camera_face_confidence', return_value=.86), \
             patch('core.camera_single.is_single_camera', return_value=False), \
             patch('core.camera_single.sample_face_profile', return_value=[]), \
             patch('core.camera_single.track_video') as track:
            box, points = automatic_camera_for_render([], 'other-streamer.mkv', 0, 150)
        self.assertEqual(box, camera)
        self.assertIsNone(points)
        track.assert_not_called()


if __name__ == '__main__':
    unittest.main()
