import json,sqlite3,tempfile,unittest
from pathlib import Path
from core import narrative_worker
class WorkerTests(unittest.TestCase):
 def test_real_database_readonly_receipt_and_idempotence(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d);db=p/'next.sqlite3'
   with sqlite3.connect(db) as c:
    c.executescript("create table clips(id text,job_id text,capture_accepted int,created real);create table jobs(id text,url text);create table clip_originals(clip_id text,manifest text);")
    c.execute("insert into clips values(?,?,1,1)",('a'*32,'b'*32))
    c.execute("insert into jobs values(?,?)",('b'*32,'https://kick.com/renato'))
    c.execute("insert into clip_originals values(?,?)",('a'*32,json.dumps({'job_id':'b'*32,'duration':90,'variant_speech':[[5,12,'Ainda vamos continuar.']]})))
   original=db.read_bytes()
   self.assertEqual(narrative_worker.run(p),1)
   receipt=json.loads((p/'narrative-observations'/('a'*32+'.json')).read_text())
   self.assertEqual(receipt['speech_state'],'UNCONFIRMED')
   self.assertFalse(receipt['publish_authorized'])
   self.assertEqual(narrative_worker.run(p),0)
   self.assertEqual(original,db.read_bytes())
 def test_untrusted_paths_rejected(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d);f=p/'outside.ts';f.write_bytes(b'1');s=f.stat()
   manifest={'files':[{'path':str(f),'size':s.st_size,'mtime_ns':s.st_mtime_ns}]}
   self.assertEqual(narrative_worker.validated_files(p,'b'*32,manifest),[])
