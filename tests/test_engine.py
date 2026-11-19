import os,sys,tempfile,unittest,subprocess,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from core import engine
class EngineTests(unittest.TestCase):
 def test_urls(self):
  self.assertEqual(engine.normalize_url('https://www.kick.com/channel'),'kick')
  self.assertEqual(engine.normalize_url('https://www.youtube.com/live/abc'),'youtube')
  for u in ('https://localhost/','http://twitch.tv/abc','https://twitch.tv.evil.invalid/a','https://u:p@kick.com/a','ftp://tiktok.com/user'):
   with self.assertRaises(ValueError):engine.normalize_url(u)
 def test_signal(self):
  with tempfile.TemporaryDirectory() as temp:
   f=Path(temp)/'sample.mp4'
   subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-y','-f','lavfi','-i','color=c=black:s=320x180:r=10','-f','lavfi','-i','sine=frequency=450:sample_rate=16000','-t','6','-c:v','libx264','-preset','ultrafast','-c:a','aac',str(f)],check=True,timeout=30)
   history=[];score,duration=engine.score_segment(f,history)
   self.assertGreater(score,0);self.assertGreater(duration,5);self.assertEqual(len(history),1)
 def test_auth_not_default(self):
  self.assertGreater(len(engine.KEY),35)
if __name__=='__main__':unittest.main()
