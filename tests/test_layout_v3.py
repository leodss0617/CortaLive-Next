"""Regression coverage for vertical clip layout: no duplicate panels or logo colorkey."""
import unittest
from unittest.mock import patch
from core.layout_v3 import filter_graph

class LayoutV3Tests(unittest.TestCase):
    def test_landscape_reaction_has_two_panels(self):
        with patch('core.layout_v3.video_size',return_value=(1920,1080)):
            graph=filter_graph('test.mp4',('left',.12,.16),720,True,True)
        self.assertIn('[top][bottom]vstack=inputs=2',graph)
        self.assertIn('ass=subtitles.ass[out]',graph)
        self.assertIn('format=rgba',graph)
        self.assertNotIn('colorkey',graph)
        self.assertIn('boxblur',graph)
        self.assertIn('force_original_aspect_ratio=decrease',graph)
    def test_vertical_composed_repositions_camera_above_game(self):
        with patch('core.layout_v3.video_size',return_value=(720,1280)),\
             patch('core.layout_v3.stacked_bands',return_value=(.18125,.41563)):
            graph=filter_graph('sample.mp4',None,720)
        self.assertIn('[camraw]crop=iw:',graph)
        self.assertIn('[gameraw]crop=iw:',graph)
        self.assertIn('[top][bottom]vstack=inputs=2',graph)
    def test_vertical_without_detected_panels_is_not_double_composed(self):
        with patch('core.layout_v3.video_size',return_value=(720,1280)),\
             patch('core.layout_v3.stacked_bands',return_value=None):
            graph=filter_graph('portrait.mp4',None,720)
        self.assertNotIn('vstack',graph)
        self.assertIn('crop=720:1280',graph)
    def test_game_only_fills_frame(self):
        with patch('core.layout_v3.video_size',return_value=(1920,1080)):
            graph=filter_graph('game.mp4',None,1080,False,False)
        self.assertIn('crop=1080:1920',graph)
        self.assertNotIn('[cam]',graph)

if __name__=='__main__':
    unittest.main()
