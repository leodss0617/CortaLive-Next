from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import closing
from unittest import TestCase,mock
import sqlite3,time
from core import editorial_quality as e
from publisher_local import gemini_api as api

class QuotaPreflight(TestCase):
 def setUp(self):
  self.h=Path(self.enterContext(TemporaryDirectory()))
  self.cfg={'enabled':True,'free_project_confirmed':True,'google_media_consent':True,'source':'ai_studio_confirmed','model':next(iter(api.MODEL_ALLOWLIST)),'rpm':15,'tpm':250000,'rpd':500,'daily_goal':50}
  with closing(sqlite3.connect(self.h/'queue.sqlite3')) as c,c:
   c.execute('CREATE TABLE gemini_requests(at REAL,model TEXT,estimate INTEGER,clip_id TEXT)')
 def seed(self,n):
  with closing(sqlite3.connect(self.h/'queue.sqlite3')) as c,c:
   c.executemany('INSERT INTO gemini_requests VALUES(?,?,?,?)',[(time.time()-120,self.cfg['model'],30000,'a'*32)]*n)
 def count(self):
  with closing(sqlite3.connect(self.h/'queue.sqlite3')) as c:return c.execute('SELECT count(*) FROM gemini_requests').fetchone()[0]
 def test_daily_cap_blocks_before_media_decode_or_hash(self):
  self.seed(50)
  with mock.patch.object(api,'_read_secret',return_value=self.cfg),mock.patch.object(e,'load_clip',side_effect=AssertionError('media must not be read')) as load:
   with self.assertRaisesRegex(ValueError,'quota or daily goal'):
    e.review(self.h,self.h,'b'*32)
   load.assert_not_called()
  self.assertEqual(self.count(),50)
 def test_preflight_does_not_consume_quota_and_reserve_remains_atomic(self):
  self.seed(49)
  e.preflight_quota(self.h,self.cfg,30000)
  self.assertEqual(self.count(),49)
  e.reserve(self.h,'b'*32,self.cfg,30000)
  self.assertEqual(self.count(),50)
  with self.assertRaisesRegex(ValueError,'quota or daily goal'):e.reserve(self.h,'c'*32,self.cfg,30000)
  self.assertEqual(self.count(),50)
