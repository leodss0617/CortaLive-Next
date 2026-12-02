import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from core import engine

class RestartStoppedTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.patch=patch.object(engine,'DB',Path(self.temp.name)/'test.sqlite3');self.patch.start();self.addCleanup(self.patch.stop);self.addCleanup(self.temp.cleanup)
  self.old=engine.create('https://kick.com/gaules');self.ident=self.old['id'];engine.exe('UPDATE jobs SET state="STOPPED",stop=1,seconds=100,segments=5 WHERE id=?',(self.ident,));engine.set_camera(self.ident,'left');engine.exe('INSERT INTO clips(id,job_id,filename,title,score,duration,created) VALUES(?,?,?,?,?,?,?)',('a'*32,self.ident,'saved.mp4','Saved',99,90,1))
 def test_new_search_preserves_history_and_camera_and_deduplicates(self):
  r=engine.restart_stopped_job(self.ident);self.assertNotEqual(r['id'],self.ident);self.assertEqual(r['state'],'QUEUED');self.assertFalse(r['already_active']);self.assertEqual(engine.qry('SELECT state,seconds FROM jobs WHERE id=?',(self.ident,),True),{'state':'STOPPED','seconds':100.0});self.assertEqual(engine.qry('SELECT camera FROM layouts WHERE job_id=?',(r['id'],),True)['camera'],'left');self.assertEqual(len(engine.qry('SELECT id FROM clips WHERE job_id=?',(self.ident,))),1);self.assertEqual(engine.restart_stopped_job(self.ident)['id'],r['id']);self.assertEqual(len(engine.qry('SELECT id FROM jobs')),2)
 def test_capacity_preserved(self):
  for i in range(3):engine.create('https://kick.com/test'+str(i))
  with self.assertRaisesRegex(ValueError,'Limite'):engine.restart_stopped_job(self.ident)
 def test_existing_paused_job_not_duplicated(self):
  j=engine.create('https://www.kick.com/GAULES/');engine.exe('UPDATE jobs SET state="PAUSED",pause_requested=1 WHERE id=?',(j['id'],))
  with self.assertRaisesRegex(ValueError,'pausado'):engine.restart_stopped_job(self.ident)
 def test_not_stopped_rejected(self):
  engine.exe('UPDATE jobs SET state="DONE" WHERE id=?',(self.ident,))
  with self.assertRaises(ValueError):engine.restart_stopped_job(self.ident)
