import tempfile,unittest,importlib.util
from pathlib import Path
p=Path(__file__).resolve().parents[1]/'publisher_local/hybrid_sync.py'
spec=importlib.util.spec_from_file_location('publisher_local.hybrid_sync_stage',p)
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class OutboxTest(unittest.TestCase):
 def test_deferred_vps_delete_never_queued(self):
  with tempfile.TemporaryDirectory() as d:
   out=m.HybridOutbox(Path(d)/'queue.sqlite3')
   try:
    event=out.tombstone('a'*32,local_only=True)
    self.assertEqual(out.db.execute('SELECT state FROM hybrid_events WHERE event_id=?',(event,)).fetchone()[0],'DONE')
    self.assertEqual(out.pending(),[])
   finally:out.close()
if __name__=='__main__':unittest.main()
