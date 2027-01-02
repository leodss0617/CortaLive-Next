import unittest,sqlite3,tempfile
from pathlib import Path
from types import SimpleNamespace
from core.virtual_audience import evaluate,VERSION
from publisher_local.audience_sync import read_report,sync_reports
class SyncTests(unittest.TestCase):
 def test_digest_and_idempotence(self):
  with tempfile.TemporaryDirectory() as p:
   c=sqlite3.connect(':memory:');c.row_factory=sqlite3.Row
   c.execute('create table clips(id,digest,duration,state)');c.execute('insert into clips values(?,?,?,?)',('a'*32,'b'*64,20,'REVIEW'))
   q=SimpleNamespace(db=c,home=Path(p))
   r=evaluate(20,[],[]);r.update(clip_id='a'*32,sha256='b'*64,duration=20)
   self.assertEqual(sync_reports(q,[{'id':'a'*32,'virtual_audience':r}]),1)
   self.assertEqual(sync_reports(q,[{'id':'a'*32,'virtual_audience':r}]),0)
   self.assertEqual(read_report(q.home,'a'*32,'b'*64,20),r)
   self.assertIsNone(read_report(q.home,'a'*32,'c'*64,20))
   r['score']=999
   self.assertEqual(sync_reports(q,[{'id':'a'*32,'virtual_audience':r}]),0)
   self.assertEqual(c.execute('select state from clips').fetchone()[0],'REVIEW')
