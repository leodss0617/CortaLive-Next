"""Regression coverage for vertical clip layout: no duplicate panels or logo colorkey."""
import unittest
from unittest.mock import patch
from core.layout_v3 import filter_graph

class LayoutV3Tests(unittest.TestCase):
    def test_landscape_reaction_has_two_panels(self):
        with patch('core.layout_v3.video_size',return_value=(1920,1080)):
            graph=filter_graph('test.mp4',('left',.12,.16),720,True,True)
        self.assertIn('[top][brandstrip][bottom]vstack=inputs=3',graph)
        self.assertIn('movie=brand_strip.png,scale=720:182',graph)
        self.assertIn('[topfgsource]scale=720:692:force_original_aspect_ratio=decrease',graph)
        self.assertIn('[bottomfgsource]scale=720:406:force_original_aspect_ratio=decrease',graph)
        self.assertIn('ass=subtitles.ass[out]',graph)
        self.assertNotIn('colorkey',graph)

    def test_vertical_without_detected_panels_is_not_double_composed(self):
        with patch('core.layout_v3.video_size',return_value=(720,1280)),\
             patch('core.legacy_top_v29.detect_existing_top',return_value=None):
            graph=filter_graph('portrait.mp4',None,720)
        self.assertNotIn('vstack',graph)
        self.assertNotIn('crop=',graph)
        self.assertIn('scale=720:1280',graph)

    def test_game_only_fills_frame(self):
        with patch('core.layout_v3.video_size',return_value=(1920,1080)):
            graph=filter_graph('game.mp4',None,1080,False,False)
        self.assertIn('crop=1080:1920',graph)
        self.assertNotIn('[cam]',graph)

if __name__=='__main__':
    unittest.main()
