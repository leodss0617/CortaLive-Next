import os
import unittest
from unittest.mock import patch
from core.layout_v3 import filter_graph

class LegacyTopOnly(unittest.TestCase):
 def test_overlay_only_the_upper_video_part(self):
  with patch('core.layout_v3.video_size',return_value=(540,960)),patch(
       'core.legacy_top_v29.detect_existing_top',return_value=(0,94,386,243,520)),patch.dict(os.environ,{'CORTALIVE_RENDER_FAST':'1'}):
   graph=filter_graph('legacy.mp4',camera=None,width=540,with_logo=True)
  self.assertIn('[camraw]crop=386:243:0:94,split=2[bgsrc][fgsrc]',graph)
  self.assertIn('geq=lum=',graph)
  self.assertIn('[topbg][soft]overlay=',graph)
  self.assertIn('[keep]scale=540:960:flags=lanczos,setsar=1[base]',graph)
  self.assertIn('[base][top]overlay=0:0',graph)
  self.assertNotIn('[gameraw]',graph)
  self.assertNotIn('[game]crop',graph)
  self.assertIn('movie=logo.png',graph)
 def test_other_vertical_sources_keep_previous_behavior(self):
  with patch('core.layout_v3.video_size',return_value=(540,960)),patch(
       'core.legacy_top_v29.detect_existing_top',return_value=None),patch(
       'core.layout_v3.stacked_bands',return_value=None):
   graph=filter_graph('vertical.mp4',camera=None,width=540)
  self.assertIn('crop=540:960',graph)
  self.assertNotIn('[base][top]overlay=0:0',graph)
 def test_landscape_still_uses_original_lower_panel(self):
  with patch('core.layout_v3.video_size',return_value=(1920,1080)),patch.dict(os.environ,{'CORTALIVE_RENDER_FAST':'1'}):
   graph=filter_graph('landscape.mp4',camera=('left',.12,.14,0,0,.28,.33),width=540)
  self.assertIn('_', '_')
  self.assertIn('[game]scale=540:576:force_original_aspect_ratio=decrease',graph)
  self.assertNotIn('[base][top]overlay=0:0',graph)

if __name__=='__main__':unittest.main()
