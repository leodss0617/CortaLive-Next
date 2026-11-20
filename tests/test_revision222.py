import os,tempfile,unittest
from pathlib import Path
from core import engine,speaker

class Revision222(unittest.TestCase):
 def test_minimum_score_above_85(self):
  self.assertEqual(engine.MIN_AUTO_SCORE,86)
  self.assertFalse(85>=engine.MIN_AUTO_SCORE)
  self.assertTrue(86>=engine.MIN_AUTO_SCORE)
 def test_lower_video_layout_intact_and_camera_crop_fills_top(self):
  filter_expression=engine.ffmpeg_filter("demo",("right",.87,.18),with_subtitles=False,with_logo=True)
  self.assertIn("crop=iw*0.246:ih*0.260",filter_expression)
  self.assertIn("overlay=W-w-",filter_expression)
  self.assertIn("vstack=inputs=2",filter_expression)
  self.assertIn("crop=ih*0.960000",filter_expression)
  self.assertNotIn("boxblur",filter_expression)
 def test_uncertain_voice_not_mislabeled(self):
  lines=speaker.classify("/missing-source.mp4",[(0.1,1.2,"teste de legenda")],None)
  self.assertEqual(lines[0][3],"unknown")
  with tempfile.TemporaryDirectory() as tmp:
   ass=Path(tmp)/"legend.ass"
   speaker.make_ass(lines,ass)
   rendered=ass.read_text(encoding="utf-8-sig")
   self.assertIn(",Fala,",rendered)
   self.assertNotIn("Streamer: teste de legenda",rendered)
 def test_user_guide_does_not_duplicate_big_text(self):
  html=(Path(__file__).resolve().parent.parent/"web/index.html").read_text()
  self.assertNotIn("O botão <b>★ Marcar momento</b> avisa ao motor",html)
  self.assertIn("id=\"showAllClips\"",html)
if __name__=="__main__":unittest.main()
