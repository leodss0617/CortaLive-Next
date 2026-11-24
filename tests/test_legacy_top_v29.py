import unittest
from unittest.mock import patch
from core.layout_v3 import filter_graph

class LegacyTopOnly(unittest.TestCase):
 def test_overlay_only_the_upper_video_part(self):
  with patch('core.layout_v3.video_size',return_value=(540,960)),patch(
       'core.legacy_top_v29.detect_existing_top',return_value=(0,94,386,243,520)):
   graph=filter_graph('legacy.mp4',camera=('left',.2,.2),width=540,with_logo=True,layout_mode='reaction')
  self.assertIn('[camraw]crop=386:243:0:94[cam]',graph)
  self.assertIn('[cam]scale=540:520:force_original_aspect_ratio=increase',graph)
  self.assertIn('[keep]scale=540:960:flags=lanczos,setsar=1[base]',graph)
  self.assertIn('[base][top]overlay=0:0',graph)
  self.assertNotIn('[gameraw]',graph)
  self.assertNotIn('[game]crop',graph)
  self.assertNotIn('movie=logo.png',graph)
 def test_other_vertical_sources_keep_previous_behavior(self):
  with patch('core.layout_v3.video_size',return_value=(540,960)),patch(
       'core.legacy_top_v29.detect_existing_top',return_value=None):
   graph=filter_graph('vertical.mp4',camera=None,width=540,layout_mode='single',focus_tracks=[])
  self.assertIn('scale=540:960',graph)
  self.assertIn('crop=540:960',graph)
  self.assertNotIn('[base][top]overlay=0:0',graph)
 def test_landscape_still_uses_original_lower_panel(self):
  with patch('core.layout_v3.video_size',return_value=(1920,1080)):
   graph=filter_graph('landscape.mp4',camera=('left',.12,.14,0,0,.28,.33),width=540,layout_mode='reaction')
  self.assertIn('scale=720:640:force_original_aspect_ratio=decrease',graph)
  self.assertIn('pad=720:640',graph)
  self.assertIn('[top][brandstrip][bottom]vstack=inputs=3',graph)
  self.assertNotIn('boxblur',graph)
  self.assertNotIn('[base][top]overlay=0:0',graph)

if __name__=='__main__':unittest.main()
