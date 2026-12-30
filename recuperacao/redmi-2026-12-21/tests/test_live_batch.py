import unittest,sqlite3,tempfile,time
from pathlib import Path
from unittest.mock import patch
from publisher_local.queue_local import Queue,digest
from publisher_local import ui_api

class LiveBatchTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name)
  self.source=self.root/'source'; self.home=self.root/'pub'; (self.source/'clips').mkdir(parents=True)
  self.src=sqlite3.connect(self.source/'next.sqlite3')
  self.src.execute('CREATE TABLE clips(id TEXT,filename TEXT,title TEXT,score REAL,duration REAL,created REAL,source_name TEXT,job_id TEXT,source_platform TEXT)')
  self.q=Queue(self.home,self.source)
  ui_api.init_submissions(self.q.db)
  self.q.db.execute('CREATE TABLE context_work(clip_id TEXT,digest TEXT,state TEXT,attempts INTEGER,retry_at REAL,updated REAL)')
  self.ids=[x*32 for x in 'abcd']; self.live='hybrid-vps-'+'e'*32; self.other='hybrid-vps-'+'f'*32
  for i,id in enumerate(self.ids):
   file=self.source/'clips'/(id+'.mp4');file.write_bytes(id.encode()); sha=digest(file);job=self.live if i!=3 else self.other
   self.src.execute('INSERT INTO clips VALUES(?,?,?,?,?,?,?,?,?)',(id,file.name,'Titulo',92,90,time.time()+i,'Streamer',job,'kick'))
   self.q.db.execute('INSERT INTO clips(id,filename,digest,score,duration,caption,created,source_name,source_platform) VALUES(?,?,?,?,?,?,?,?,?)',(id,file.name,sha,92,90,'Exemplo #Streamer',time.time()+i,'Streamer','kick'))
   self.q.db.execute("INSERT INTO context_work VALUES(?,?,'DONE',0,0,0)",(id,sha))
  self.src.commit();self.q.db.commit()
  self.options={'account':'target','username':'clipesd.s.s','can_post':True,'privacy':['PUBLIC_TO_EVERYONE'],'public_only_direct':True,'duration_max':600,'interactions':{'allow_comment':True,'allow_duet':False,'allow_stitch':False},'noncommercial':True}
  self.patches=[patch.object(ui_api,'HOME',self.home),patch.object(ui_api,'Queue',side_effect=lambda:Queue(self.home,self.source)),patch.object(ui_api,'options',return_value=self.options)]
  for p in self.patches:p.start()
 def tearDown(self):
  for p in reversed(self.patches):p.stop()
  self.q.db.close();self.src.close();self.tmp.cleanup()
 def body(self,ids=None):
  return {'account':'target','live_id':self.live,'items':[{'id':id,'review_digest':self.q.db.execute('SELECT digest FROM clips WHERE id=?',(id,)).fetchone()[0],'caption':'Exemplo #Streamer'} for id in (ids or self.ids[:2])],
  'reviewed':True,'rights':True,'consent':True,'noncommercial':True,'music_confirmed':True,'privacy':'PUBLIC_TO_EVERYONE','public_only_direct':True,'allow_comment':False,'allow_duet':False,'allow_stitch':False}
 def submissions(self):
  return self.q.db.execute('SELECT clip_id,state FROM zernio_submissions ORDER BY clip_id').fetchall()
 def test_existing_batch_only_future_clip_not_authorized(self):
  r=ui_api.enqueue_batch(self.body())
  self.assertEqual(r['queued'],2)
  self.assertEqual([tuple(x) for x in self.submissions()],[(self.ids[0],'QUEUED'),(self.ids[1],'QUEUED')])
 def test_wrong_live_rolls_back_everything(self):
  with self.assertRaises(ValueError):ui_api.enqueue_batch(self.body([self.ids[0],self.ids[3]]))
  self.assertFalse(self.submissions())
 def test_missing_consent_never_queues(self):
  with self.assertRaises(ValueError):ui_api.enqueue_batch(dict(self.body(),consent=False))
  self.assertFalse(self.submissions())
 def test_digest_changed_rolls_back(self):
  b=self.body();b['items'][1]['review_digest']='1'*64
  with self.assertRaises(ValueError):ui_api.enqueue_batch(b)
  self.assertFalse(self.submissions())
 def test_deleted_clip_rolls_back(self):
  self.src.execute('DELETE FROM clips WHERE id=?',(self.ids[1],));self.src.commit()
  with self.assertRaises(ValueError):ui_api.enqueue_batch(self.body())
  self.assertFalse(self.submissions())
 def test_privacy_lane_change_blocks_batch(self):
  self.options['public_only_direct']=False
  with self.assertRaises(ValueError):ui_api.enqueue_batch(self.body())
  self.assertFalse(self.submissions())
 def test_listing_groups_by_job_and_has_digest(self):
  data=ui_api.listing();rows={r['id']:r for r in data['clips']}
  self.assertEqual(rows[self.ids[0]]['live_id'],self.live)
  self.assertEqual(rows[self.ids[3]]['live_id'],self.other)
  self.assertEqual(rows[self.ids[0]]['review_digest'],self.body()['items'][0]['review_digest'])
 def test_all_generated_captions_have_streamer_hashtag(self):
  caption=ui_api.ensure_streamer_hashtag('Uma conversa\n#A #B #C #D #E','ElgatoWin')
  self.assertIn('#ElgatoWin',caption)
  self.assertEqual(len(caption.splitlines()[-1].split()),5)
  self.assertEqual(ui_api.ensure_streamer_hashtag(caption,'ElgatoWin'),caption)
