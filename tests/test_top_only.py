import os
import unittest
from unittest.mock import patch
from core import layout_v3

class TopOnlyRegression(unittest.TestCase):
 def test_landscape_bottom_pipeline_unchanged(self):
  with patch.dict(os.environ,{'CORTALIVE_RENDER_FAST':'1'}),patch('core.layout_v3.video_size',return_value=(1920,1080)):
   graph=layout_v3.filter_graph('sample.mp4',('left',.2,.2,0,0,.35,.40),540,with_logo=True)
  # The lower panel stays in its previous layout: no zoom, same padding and area.
  self.assertIn('[game]scale=540:576:force_original_aspect_ratio=decrease:flags=lanczos,pad=540:576:(ow-iw)/2:(oh-ih)/2:color=0x102233,setsar=1[bottom]',graph)
  self.assertIn('[top][bottom]vstack=inputs=2',graph)
  self.assertIn('[topbgsource]scale=540:384:force_original_aspect_ratio=increase',graph)
  self.assertIn('[topfgsource]scale=540:384:force_original_aspect_ratio=decrease',graph)
  self.assertIn('movie=logo.png',graph)
 def test_full_webcam_safety_margin_in_code(self):
  from pathlib import Path
  s=(Path(__file__).resolve().parents[1]/'core/webcam_rect_v27.py').read_text()
  self.assertIn('max(.33,cw+.055)',s)
  self.assertIn('max(.36,ch+.065)',s)
if __name__=='__main__':unittest.main()
