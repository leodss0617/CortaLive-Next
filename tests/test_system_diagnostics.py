import sqlite3,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from core import engine
from publisher_local import ui_api
class DiagnosticTests(unittest.TestCase):
 def test_empty_and_missing_records_read_only(self):
  with tempfile.TemporaryDirectory() as td:
   root=Path(td);home=root/'publisher';home.mkdir();(root/'clips').mkdir()
   with patch.object(engine,'DATA',root),patch.object(ui_api,'HOME',home):
    self.assertFalse(engine.system_diagnostics()['publisher']['available'])
    p=home/'queue.sqlite3';c=sqlite3.connect(p)
    c.executescript("""CREATE TABLE clips(id TEXT,filename TEXT,state TEXT);
    INSERT INTO clips VALUES('a','present.mp4','REVIEW'),('b','missing.mp4','READY');
    CREATE TABLE hybrid_events(action TEXT,state TEXT,last_error TEXT);
    INSERT INTO hybrid_events VALUES('ANALYZE','FAILED','FINAL_CLIP_UNAVAILABLE'),('ANALYZE','FAILED','NETWORK'),('ANALYZE','PENDING',''),('DELETE','DONE','');""")
    c.commit();c.close();(root/'clips'/'present.mp4').write_bytes(b'example')
    before=p.read_bytes();d=engine.system_diagnostics()
    self.assertEqual(d['publisher']['review_available'],1)
    self.assertEqual(d['publisher']['review_missing'],1)
    self.assertEqual(d['hybrid']['historical_unavailable'],1)
    self.assertEqual(d['hybrid']['failed'],1)
    self.assertEqual(d['hybrid']['pending_analysis'],1)
    self.assertEqual(p.read_bytes(),before)
    self.assertNotIn(str(root),str(d))
if __name__=='__main__':unittest.main()
