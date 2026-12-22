import unittest
from unittest.mock import patch

from core.camera_single import (_motion_center, crop_geometry, is_single_camera,
                               matte_bounds, resolve_haar_cascade, smooth_centers)
from core.layout_v3 import filter_graph
from core import engine, layout_v3


class CameraSingleTests(unittest.TestCase):
    def test_resolves_termux_haar_xml_without_cv2_data(self):
        import cv2

        path = resolve_haar_cascade(cv2)

        self.assertIsNotNone(path)
        self.assertTrue(path.endswith("haarcascade_frontalface_default.xml"))
        self.assertFalse(cv2.CascadeClassifier(path).empty())

    def test_lost_face_holds_last_center_before_recentering(self):
        centers = smooth_centers([0.50, 0.62, None, None, None, None],
                                 width=1920, crop_width=540, fps=1,
                                 hold_seconds=2, recenter_seconds=3)

        self.assertEqual(centers[2], centers[1])
        self.assertEqual(centers[3], centers[1])
        self.assertGreater(centers[4], centers[5])
        self.assertAlmostEqual(centers[-1], 0.5, delta=0.03)

    def test_reappearing_face_resumes_from_safe_center_without_jump(self):
        centers = smooth_centers([0.30, 0.30, None, None, None, 0.70, 0.70],
                                 width=1920, crop_width=540, fps=1,
                                 hold_seconds=2, recenter_seconds=3)

        self.assertAlmostEqual(centers[2], centers[1])
        self.assertGreater(centers[4], centers[3])
        self.assertLess(abs(centers[5] - centers[4]), 0.1)
        self.assertGreater(centers[6], centers[5])

    def test_large_left_right_targets_are_rate_limited(self):
        centers = smooth_centers([0.25] * 5 + [0.75] * 30 + [0.25] * 30,
                                 width=1920, crop_width=540, fps=4)

        self.assertLessEqual(max(abs(b - a) for a, b in zip(centers, centers[1:])),
                             180 / 1920 / 4 + 1e-9)
        self.assertLess(min(centers), 0.30)
        self.assertGreater(max(centers), 0.70)

    def test_crop_center_keeps_detected_face_inside_safe_crop(self):
        centers = smooth_centers([0.97], width=1920, crop_width=540, fps=1,
                                 face_boxes=[(1770, 1850)])

        left = centers[0] * 1920 - 540 / 2
        self.assertLessEqual(left, 1770 - 24)
        self.assertGreaterEqual(left + 540, 1850 + 24)

    def test_crop_geometry_uses_exact_9_16_active_area(self):
        self.assertEqual(crop_geometry(1920, 972), (540, 960))

    def test_letterbox_detection_ignores_dark_scene_rows_inside_image(self):
        import numpy as np

        frame = np.full((1080, 1920), 100, dtype=np.uint8)
        frame[:52] = 22
        frame[1024:] = 22
        frame[914:996] = 10

        self.assertEqual(matte_bounds(frame), (52, 1024))

    def test_single_camera_profile_overrides_false_room_rectangle(self):
        camera_face = [(0.50, 0.57, 0.18)] * 5
        reaction_face = [(0.88, 0.27, 0.05)] * 5
        false_left_box = ("left", 0.108, 0.214, 0.0, 0.061, 0.216, 0.306)

        self.assertTrue(is_single_camera(camera_face, false_left_box))
        self.assertFalse(is_single_camera(reaction_face, None))

    def test_single_camera_graph_uses_fixed_size_moving_crop(self):
        with patch("core.layout_v3.video_size", return_value=(1920, 1080)), \
             patch("core.layout_v3.detect_content_bounds", return_value=(52, 1024)):
            graph = filter_graph("camera.mp4", None, 720,
                                 face_track=[(0.0, 0.42), (1.0, 0.55)])

        self.assertIn("crop=540:960", graph)
        self.assertIn("crop=540:960:", graph)
        self.assertIn(":58,scale=720:1280", graph)
        self.assertIn("scale=720:1280", graph)
        self.assertIn(r"if(lt(t\,1.000)", graph)
        self.assertNotIn("vstack", graph)

    def test_single_camera_logo_is_in_upper_right_with_safe_margin(self):
        with patch("core.layout_v3.video_size", return_value=(1920, 1080)), \
             patch("core.layout_v3.detect_content_bounds", return_value=(52, 1024)):
            graph = filter_graph("camera.mp4", None, 720, True, False,
                                 face_track=[(0.0, 0.5)])

        self.assertIn("movie=logo.png,format=rgba,scale=166:-2[logo]", graph)
        self.assertIn("overlay=W-w-29:29", graph)

    def test_logo_asset_is_transparent_and_uses_original_raster(self):
        import cv2
        from pathlib import Path

        image = cv2.imread(str(Path(__file__).parents[1] / "assets" /
                               "clipesdss_logo.png"), cv2.IMREAD_UNCHANGED)

        self.assertEqual(image.shape, (256, 256, 4))
        self.assertLess(int(image[:, :, 3].min()), 255)

    def test_single_camera_mode_is_saved_without_schema_change(self):
        with patch("core.engine.qry", return_value={"id": "job"}), \
             patch("core.engine.exe") as save:
            result = engine.set_camera("job", "single")

        self.assertEqual(result["camera"], "single")
        self.assertEqual(save.call_args.args[1], ("job", "single"))

    def test_automatic_choice_overrides_false_rectangle_but_keeps_reaction(self):
        room_rectangle = ("left", .108, .214, 0, .061, .216, .306)
        reaction_rectangle = ("right", .875, .264, .759, .161, .231, .206)
        single_profile = [(.5, .57, .18)] * 5
        reaction_profile = [(.88, .27, .05)] * 5
        with patch("core.engine.camera_for_render", side_effect=[room_rectangle,
                                                                  reaction_rectangle]), \
             patch("core.camera_single.sample_face_profile",
                   side_effect=[single_profile, reaction_profile]), \
             patch("core.camera_single.camera_face_confidence", side_effect=[.0, .9]), \
             patch("core.camera_single.track_video", return_value=[(0, .5)]) as track:
            single = engine.automatic_camera_for_render([], "single.mkv", 0, 30)
            reaction = engine.automatic_camera_for_render([], "reaction.mkv", 0, 30)

        self.assertEqual(single, (None, [(0, .5)]))
        self.assertEqual(reaction, (reaction_rectangle, None))
        track.assert_called_once_with("single.mkv", 0, 30)

    def test_primary_face_detector_uses_termux_cascade_resolver(self):
        import cv2
        import numpy as np

        class Capture:
            def isOpened(self): return True
            def get(self, prop):
                if prop == cv2.CAP_PROP_FRAME_WIDTH: return 320
                if prop == cv2.CAP_PROP_FRAME_HEIGHT: return 180
                return 0
            def set(self, prop, value): return True
            def read(self): return True, np.zeros((180, 320, 3), dtype=np.uint8)
            def release(self): pass

        class Cascade:
            def empty(self): return False
            def detectMultiScale(self, gray, *args, **kwargs):
                return [(90, 45, 48, 48)]

        with patch('core.camera_single.resolve_haar_cascade', return_value='cascade.xml'), \
             patch('cv2.VideoCapture', return_value=Capture()), \
             patch('cv2.CascadeClassifier', return_value=Cascade()):
            tracks = layout_v3.detect_primary_faces('termux.mkv', 0, 20)
        self.assertGreaterEqual(len(tracks), 2)

    def test_empty_webcam_majority_uses_single_content_tracking(self):
        rectangle = ("left", .12, .2, 0., .1, .24, .14)
        with patch("core.engine.camera_for_render", return_value=rectangle), \
             patch("core.camera_single.camera_face_confidence", return_value=3/7), \
             patch("core.camera_single.sample_face_profile", return_value=[]), \
             patch("core.camera_single.track_video", return_value=[(0, .5)]) as track:
            result = engine.automatic_camera_for_render([], "mostly-empty.mkv", 0, 150)
        self.assertEqual(result, (None, [(0, .5)]))
        track.assert_called_once_with("mostly-empty.mkv", 0, 150)

    def test_motion_fallback_ignores_static_scene_and_tracks_coherent_change(self):
        import numpy as np

        previous = np.zeros((180, 320), dtype=np.uint8)
        still = _motion_center(previous, previous.copy())
        moving = previous.copy()
        moving[70:110, 205:245] = 255
        center = _motion_center(previous, moving)

        self.assertIsNone(still)
        self.assertIsNotNone(center)
        self.assertGreater(center, 0.6)


if __name__ == "__main__":
    unittest.main()
