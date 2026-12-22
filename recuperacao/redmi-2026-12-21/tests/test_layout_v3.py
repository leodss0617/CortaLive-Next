import unittest
from unittest.mock import patch

from core import layout_v3


class SplitLiveLayoutTests(unittest.TestCase):
    def test_brand_layout_fills_three_contiguous_panels_without_blurred_padding(self):
        with patch.object(layout_v3, 'video_size', return_value=(1920, 1080)), \
             patch.object(layout_v3, '_adaptive_crop_positions', return_value=[(0, 352), (2, 400)]), \
             patch('pathlib.Path.is_file', return_value=True):
            graph = layout_v3.filter_graph(
                'live.mp4', camera=('left', 0.15, 0.2, 0, 0, 0.35, 0.4),
                width=720, with_logo=True, layout_mode='reaction')

        self.assertIn('scale=720:486:force_original_aspect_ratio=increase', graph)
        self.assertNotIn('[game]crop=', graph)
        self.assertIn('pad=720:640:', graph)
        self.assertIn('scale=720:640:force_original_aspect_ratio=decrease', graph)
        self.assertIn('scale=-2:154:flags=lanczos', graph)
        self.assertIn('pad=720:154:(ow-iw)/2:0', graph)
        self.assertIn('[top][brandstrip][bottom]vstack=inputs=3[pre]', graph)
        self.assertIn('scale=720:486:', graph)
        self.assertIn('scale=720:640:', graph)
        self.assertIn('scale=-2:154:', graph)
        self.assertNotIn('[game]crop=', graph)
        self.assertIn('pad=720:640:', graph)
        self.assertNotIn('lt(t,', graph)
        self.assertNotIn('boxblur', graph)
        self.assertNotIn('overlay=(W-w)/2:(H-h)/2', graph)
