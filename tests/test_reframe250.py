import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from core import engine
from unittest.mock import patch
from core.webcam_ffmpeg import detect

class FFmpegWebcamTests(unittest.TestCase):
    def make_source(self,path,with_cam):
        draw=("drawbox=x=0:y=0:w=160:h=105:color=black@1:t=fill,"
              "drawbox=x=0:y=0:w=160:h=105:color=white@1:t=5") if with_cam else "null"
        subprocess.run(
            ["ffmpeg","-hide_banner","-loglevel","error","-y",
             "-f","lavfi","-i","testsrc2=s=640x360:r=10","-t","12",
             "-vf",draw,"-c:v","libx264","-preset","ultrafast",str(path)],
            check=True,timeout=60)
    def test_detect_top_left_overlay_without_cv2(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"with_cam.mp4"
            self.make_source(p,True)
            self.assertEqual(detect(p)[0],"left")
    def test_no_overlay_no_fake_camera(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"without_cam.mp4"
            self.make_source(p,False)
            self.assertIsNone(detect(p))
    def test_webcam_and_game_have_their_own_panels_and_brand_strip(self):
        with patch("core.layout_v3.video_size",return_value=(1920,1080)):
            graph=engine.ffmpeg_filter("test",("left",.12,.16),True,True,layout_mode="reaction")
        self.assertIn("[top][brandstrip][bottom]vstack=inputs=3",graph)
        self.assertIn("[camraw]crop=652:420:0:0[cam]",graph)
        self.assertIn("[bottom]",graph)
        self.assertIn("force_original_aspect_ratio=decrease",graph)
        self.assertIn("scale=720:486:force_original_aspect_ratio=increase",graph)
        self.assertIn("pad=720:640:(ow-iw)/2:(oh-ih)/2",graph)
        self.assertNotIn("boxblur",graph)
    def test_quality_prefers_1080(self):
        import inspect
        self.assertIn("1080p,720p,best",inspect.getsource(engine.find_source))
    def test_no_webcam_no_fake_top_panel(self):
        with patch("core.layout_v3.video_size",return_value=(1920,1080)):
            graph=engine.ffmpeg_filter("test",None,False,False)
        self.assertNotIn("vstack",graph)
        self.assertNotIn("boxblur",graph)

if __name__=="__main__":unittest.main()
