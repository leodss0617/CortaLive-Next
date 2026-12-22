import unittest

from core.layout_v3 import select_crop_position, select_crop_position_from_band, should_apply_band_position, smooth_crop_positions, crop_position_expression


class AdaptiveCropTests(unittest.TestCase):
    def test_centered_composition_stays_center_when_side_content_is_not_stronger(self):
        scores = [0] * 320
        scores[55:265] = [4] * 210
        self.assertEqual(select_crop_position(scores, 202, 320), 59)

    def test_moves_to_strong_side_content_that_the_centered_crop_misses(self):
        scores = [1] * 320
        scores[0:48] = [20] * 48
        self.assertLess(select_crop_position(scores, 202, 320), 30)

    def test_preserves_salient_outer_edge_menu_content(self):
        scores = [10] * 320
        scores[:32] = [5] * 32
        scores[-32:] = [5] * 32
        self.assertEqual(select_crop_position(scores, 202, 320), 0)

    def test_preserves_left_edge_text_when_webcam_is_on_the_right(self):
        scores = [10] * 320
        scores[:32] = [5] * 32
        scores[-32:] = [5] * 32
        self.assertEqual(select_crop_position(scores, 202, 320, webcam=(0.75, 0.1, 0.24, 0.2)), 0)

    def test_prefers_text_edge_opposite_webcam_over_a_more_detailed_thumbnail_edge(self):
        scores = [10] * 320
        scores[:32] = [5] * 32
        scores[-32:] = [30] * 32
        self.assertEqual(select_crop_position(scores, 202, 320, webcam=(0.75, 0.1, 0.24, 0.2)), 0)

    def test_avoids_webcam_if_non_overlapping_crop_keeps_comparable_content(self):
        scores = [5] * 320
        scores[200:250] = [6] * 50
        x = select_crop_position(scores, 202, 320, webcam=(0.72, 0.15, 0.27, 0.30))
        self.assertLessEqual(x + 202, round(0.72 * 320))

    def test_lower_text_band_recenters_when_it_keeps_more_of_the_line(self):
        scores = [0] * 320
        scores[20:280] = [10] * 260
        self.assertEqual(select_crop_position_from_band(scores, 202, 320), 59)

    def test_smoothing_bounds_each_crop_move(self):
        result = smooth_crop_positions([60, 0, 110], max_step=20)
        self.assertEqual(result, [60, 60, 80])

    def test_left_menu_edge_is_not_overridden_by_a_right_aligned_lower_panel(self):
        self.assertFalse(should_apply_band_position(0, 116, 59))

    def test_centered_subtitle_band_can_override_left_menu_crop(self):
        self.assertTrue(should_apply_band_position(0, 58, 59))

    def test_smoothing_keeps_the_first_scene_crop_at_the_clip_start(self):
        self.assertEqual(smooth_crop_positions([0, 100, 100], max_step=100), [0, 100, 100])

    def test_smoothing_rejects_a_single_sample_crop_spike(self):
        self.assertEqual(smooth_crop_positions([200, 0, 200], max_step=40), [200, 200, 200])

    def test_expression_interpolates_positions_over_time(self):
        expression = crop_position_expression([(0, 10), (2, 30)])
        self.assertIn('t', expression)
        self.assertIn('10', expression)
        self.assertIn('30', expression)
        self.assertIn('2', expression)


if __name__ == '__main__':
    unittest.main()
