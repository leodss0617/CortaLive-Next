import json,sqlite3,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from core import engine,render_queue_v28 as queue
class CreativeTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
  self.root=Path(self.temp.name)
  self.patch=patch.multiple(engine,DATA=self.root,DB=self.root/'next.sqlite3');self.patch.start();self.addCleanup(self.patch.stop)
  self.job=engine.create('https://kick.com/teststream')['id'];self.cid='a'*32
  self.folder=self.root/'sessions'/self.job;self.folder.mkdir(parents=True)
  self.source=self.folder/'block.ts';self.source.write_bytes(b'source')
  st=self.source.stat()
  engine.exe("INSERT INTO clips(id,job_id,filename,title,score,duration,created,source_name,source_platform) VALUES(?,?,?,?,?,?,?,?,?)",(self.cid,self.job,'a.mp4','Original',90,90,time.time(),'teststream','kick'))
  engine.exe('INSERT INTO clip_originals VALUES(?,?)',(self.cid,json.dumps({'job_id':self.job,'files':[{'path':str(self.source),'size':st.st_size,'mtime_ns':st.st_mtime_ns}],'offset':0,'duration':90})))
 def test_feedback_persistent_and_stats(self):
  engine.save_clip_feedback(self.cid,1,'reaction');engine.save_clip_feedback(self.cid,-1,'reaction')
  r=engine.streamer_stats()[0];self.assertEqual((r['rated'],r['disliked'],r['clips']),(1,1,1))
  self.assertEqual(engine.learned_layout('teststream','kick'),'')
  for i in range(2):
   cid=str(i)*32
   engine.exe("INSERT INTO clips(id,job_id,filename,title,score,duration,created,source_name,source_platform) VALUES(?,?,?,?,?,?,?,?,?)",(cid,self.job,cid+'.mp4','Original',90,90,time.time(),'teststream','kick'))
   engine.save_clip_feedback(cid,1,'reaction')
  self.assertEqual(engine.learned_layout('teststream','kick'),'reaction')
  self.assertAlmostEqual(engine.rated_candidate_priority(self.job,90),1/3)
  with self.assertRaises(ValueError):engine.save_clip_feedback(self.cid,True,'reaction')
 def test_edit_idempotence_and_original_identity(self):
  self.assertTrue(engine.clip_tools(self.cid)['original_available'])
  with patch.object(queue,'enqueue_edit',return_value=True):
   i=engine.request_clip_edit(self.cid,'reaction')
   self.assertEqual(i,engine.request_clip_edit(self.cid,'reaction'))
   with self.assertRaises(ValueError):engine.request_clip_edit(self.cid,'solo')
   self.assertEqual(len(engine.qry('SELECT * FROM clips')),1)
  self.source.write_bytes(b'changed original')
  self.assertFalse(engine.clip_tools(self.cid)['original_available'])
  with self.assertRaises(ValueError):engine.request_clip_edit(self.cid,'group')
 def test_recovery_and_cleanup(self):
  with patch.object(queue,'enqueue_edit',return_value=True) as enq:
   i=engine.request_clip_edit(self.cid,'reaction')
   engine.exe("UPDATE clip_edits SET state='rendering',attempts=1 WHERE id=?",(i,))
   queue.recover_edits(engine,boot=True)
   self.assertEqual(engine.qry('SELECT state FROM clip_edits WHERE id=?',(i,),True)['state'],'pending')
   self.assertEqual(enq.call_count,2)
  (self.root/'edits').mkdir();f=self.root/'edits'/(i+'.mp4');f.write_bytes(b'edit')
  engine.exe("UPDATE clip_edits SET state='done' WHERE id=?",(i,))
  engine.exe('DELETE FROM clips WHERE id=?',(self.cid,))
  engine.cleanup_clip_edits()
  self.assertFalse(f.exists());self.assertEqual(engine.qry('SELECT * FROM clip_edits'),[])
  self.assertEqual(engine.qry('SELECT * FROM clip_originals'),[])
if __name__=='__main__':unittest.main()
