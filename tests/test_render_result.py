import tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from core import render_queue_v28 as q
class ResultTests(unittest.TestCase):
 def test_saved_requires_file_and_database(self):
  with tempfile.TemporaryDirectory() as td:
   root=Path(td);(root/'clips').mkdir();f=root/'clips'/'clip.mp4'
   task=('auto','job','a'*32,(),0,90,90)
   e=SimpleNamespace(DATA=root,qry=lambda *a:{'filename':'clip.mp4'})
   q._record_result(e,task,'saved','Clipe salvo')
   self.assertEqual(q.snapshot()['last_result']['state'],'failed')
   f.write_bytes(b'video')
   q._record_result(e,task,'saved','Clipe salvo')
   self.assertEqual(q.snapshot()['last_result']['state'],'saved')
   q._last_result.clear()
if __name__=='__main__':unittest.main()
