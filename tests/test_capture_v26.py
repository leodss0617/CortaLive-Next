import tempfile
import unittest
from pathlib import Path
from core.capture_v26 import changed_files,retry_delay,MAX_RETRIES,STALL_SECONDS
class CaptureRecoveryTests(unittest.TestCase):
 def test_byte_growth_resets_watchdog(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/"segment.ts"
   p.write_bytes(b"a"*100)
   active,snap=changed_files([p],())
   self.assertTrue(active)
   active,same=changed_files([p],snap)
   self.assertFalse(active)
   p.write_bytes(b"a"*200)
   active,after=changed_files([p],same)
   self.assertTrue(active)
   self.assertNotEqual(same,after)
 def test_reconnect_delay_is_capped(self):
  self.assertGreater(retry_delay(4),retry_delay(1))
  self.assertLessEqual(retry_delay(100),60)
  self.assertGreater(MAX_RETRIES,1)
  self.assertGreater(STALL_SECONDS,95)
 def test_android_displays_reconnecting(self):
  root=Path(__file__).resolve().parents[1]
  s=(root/"web"/"app.js").read_text()
  self.assertIn("RECONNECTING:'Reconectando'",s)
  self.assertIn("engineLabel()",s)
 def test_device_specific_pairing(self):
  root=Path(__file__).resolve().parents[1]
  src=(root/"android/app/src/main/java/br/com/cortalive/next/MainActivity.java").read_text()
  self.assertIn('key_"+preferred()',src)
  self.assertIn('rememberPairing(String key)',src)
if __name__=="__main__":unittest.main()
