import sqlite3, tempfile, unittest, time
from pathlib import Path
from unittest.mock import patch
from publisher_local import editorial_policy as e, ui_api
from publisher_local.queue_local import Queue
from publisher_local.zernio_send import init_submissions
class MinScoreTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(); root=Path(self.tmp.name)
  self.q=Queue(root/'queue',root/'source'); self.q.source.mkdir(exist_ok=True)
  (self.q.source/'editorial-score-required.enabled').touch()
  self.ident='a'*32;self.sha='b'*64
  with sqlite3.connect(self.q.source/'next.sqlite3') as db:
   db.execute('CREATE TABLE clips(id TEXT,editorial_score REAL,editorial_state TEXT,editorial_digest TEXT,editorial_version TEXT)')
   db.execute('INSERT INTO clips VALUES(?,?,?,?,?)',(self.ident,75,'REVIEWED',self.sha,e.VERSION))
  init_submissions(self.q.db)
 def tearDown(self): self.q.db.close(); self.tmp.cleanup()
 def test_saved_cutoff(self):
  self.assertEqual(e.minimum(self.q),85)
  self.assertIsNone(e.score(self.q,self.ident,self.sha,99))
  self.assertEqual(e.set_minimum(self.q,70),70)
  self.assertEqual(e.score(self.q,self.ident,self.sha,99),75)
  self.assertIsNone(e.score(self.q,self.ident,'c'*64,99))
  e.set_minimum(self.q,75)
  self.assertIsNone(e.score(self.q,self.ident,self.sha,99))
  e.set_minimum(self.q,0)
  with sqlite3.connect(self.q.source/'next.sqlite3') as db: db.execute("UPDATE clips SET editorial_state='UNCERTAIN'")
  self.assertIsNone(e.score(self.q,self.ident,self.sha,99))
 def test_invalid_threshold_keeps_previous(self):
  e.set_minimum(self.q,55)
  for bad in (-1,101,True,None,'50',50.5):
   with self.assertRaises(ValueError):e.set_minimum(self.q,bad)
  self.assertEqual(e.minimum(self.q),55)
 def test_api_persists_without_queue_or_pause_change(self):
  with patch.object(ui_api,'HOME',self.q.home),patch.object(ui_api,'Queue',side_effect=lambda:Queue(self.q.home,self.q.source)):
   self.assertEqual(ui_api.set_minimum_score(60),{'minimum_score':60})
  self.assertEqual(e.minimum(self.q),60)
  self.assertFalse((self.q.home/'pause').exists())
  self.assertEqual(self.q.db.execute('select count(*) from zernio_submissions').fetchone()[0],0)
import publisher_local.test_ui_api as fixture_module
class MinScoreListingTests(unittest.TestCase):
 def setUp(self):
  fixture_module.PublicationUITests.setUp(self)
  q=Queue(self.home,self.source);sha=q.db.execute('SELECT digest FROM clips WHERE id=?',(self.ident,)).fetchone()[0];q.db.close()
  (self.source/'editorial-score-required.enabled').touch()
  with sqlite3.connect(self.source/'next.sqlite3') as db:
   for k,v in e.FIELDS.items():db.execute('ALTER TABLE clips ADD COLUMN '+k+' '+v)
   db.execute('UPDATE clips SET editorial_score=75,editorial_state=?,editorial_digest=?,editorial_version=?',('REVIEWED',sha,e.VERSION))
  fixture_module.PublicationUITests.finish_audio(self)
 def tearDown(self):fixture_module.PublicationUITests.tearDown(self)
 def test_listing_and_enqueue_share_minimum(self):
  before=ui_api.listing();self.assertEqual(before['minimum_score'],85);self.assertFalse(before['clips'][0]['publication_eligible'])
  with self.assertRaises(ValueError):ui_api.enqueue(self.ident,self.body)
  ui_api.set_minimum_score(70)
  current=ui_api.listing();self.assertEqual(current['minimum_score'],70);self.assertTrue(current['clips'][0]['publication_eligible'])
  self.assertEqual(current['clips'][0]['publication_min_score'],70)
  ui_api.enqueue(self.ident,self.body)
  q=Queue(self.home,self.source)
  try:
   self.assertEqual(q.db.execute('select state from zernio_submissions').fetchone()[0],'QUEUED')
   from publisher_local.background import process
   ui_api.set_minimum_score(80)
   with patch('publisher_local.background.upload') as upload,patch('publisher_local.background.creator') as creator:
    process(q,'not-real',time.time()+1);upload.assert_not_called();creator.assert_not_called()
   self.assertEqual(q.db.execute('select state from zernio_submissions').fetchone()[0],'QUEUED')
  finally:q.db.close()
