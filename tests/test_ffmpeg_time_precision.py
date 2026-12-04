import unittest,subprocess,tempfile
from pathlib import Path
from core.remote_render import validated
class TimePrecisionTests(unittest.TestCase):
 def test_float_boundary_is_valid_ffmpeg_time(self):
  offset=2.2737367544323206e-12
  meta=validated(dict(id='a'*32,sha256='b'*64,duration=300,offset=offset,score=95,platform='kick',source_name='Teste',camera='auto',context=[]))
  self.assertEqual(meta['offset'],0.)
  for start in (offset,0.,0.000001,1.234567):
   r=subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=64x64:d=2','-ss',f'{start:.6f}','-t','0.100000','-f','null','-'],capture_output=True)
   self.assertEqual(r.returncode,0,r.stderr)
 def test_render_and_proxy_do_not_use_raw_float_time(self):
  root=Path(__file__).resolve().parents[1]
  self.assertNotIn("'-ss',str(start)",(root/'core/engine.py').read_text())
  self.assertNotIn('str(source_manifest["offset"])',(root/'publisher_local/hybrid_sync_worker.py').read_text())
if __name__=='__main__':unittest.main()
