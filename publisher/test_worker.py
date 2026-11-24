"""Offline regression tests; never contact Buffer or Cloudinary."""
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock

from publisher.worker import Queue, save_config, read_config, open_source, clip_path, Buffer

class PublisherTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.source=Path(self.tmp.name)/'source'
        self.home=Path(self.tmp.name)/'publisher'
        (self.source/'clips').mkdir(parents=True)
        self.db=sqlite3.connect(self.source/'next.sqlite3')
        self.db.executescript('''CREATE TABLE clips(id TEXT, filename TEXT,title TEXT,score REAL,duration REAL,created REAL,source_channel_id TEXT,source_name TEXT);
            CREATE TABLE jobs(state TEXT);''')
        self.cfg={'since':time.time()-60,'enabled':False,'allowed_sources':[],'channel':'channel'}
        self.q=Queue(self.home,self.source)
        save_config(self.home,self.cfg)
        self.buffer=Mock(channel='channel')
        self.buffer.create.return_value={'id':'post123','status':'scheduled'}
        self.buffer.status.return_value={'id':'post123','channelId':'channel','status':'sent'}
        self.cloud=Mock()
        self.cloud.host.return_value='https://res.cloudinary.com/test/video/upload/file.mp4'
        self.cloud.cleanup.return_value=True
    def tearDown(self):
        self.q.db.close()
        self.db.close()
        self.tmp.cleanup()
    def add(self,ident,score=96,source='licensed',content=None,duration=90,created=None):
        filename=ident+'.mp4'
        (self.source/'clips'/filename).write_bytes(content or ident.encode())
        self.db.execute('INSERT INTO clips VALUES(?,?,?,?,?,?,?,?)',
            (ident,filename,'Destaque',score,duration,created or time.time(),source,'Streamer'))
        self.db.commit()
    def active(self):
        self.cfg.update(enabled=True,allowed_sources=['licensed'])
        save_config(self.home,self.cfg)
    def test_read_only_source(self):
        with open_source(self.source) as conn:
            with self.assertRaises(sqlite3.OperationalError):conn.execute("DELETE FROM clips")
        self.add('a')
        self.q.scan(self.cfg)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM clips').fetchone()[0],1)
    def test_no_upload_without_activation(self):
        self.add('a')
        self.q.scan(self.cfg)
        self.q.tick(self.cfg,self.buffer,self.cloud)
        self.assertEqual(self.q.rows()[0]['state'],'REVIEW')
        self.cloud.host.assert_not_called()
        self.buffer.create.assert_not_called()
    def test_filters_and_dedup(self):
        self.add('a',content=b'same')
        self.add('b',content=b'same')
        self.add('low',score=80)
        self.add('old',created=time.time()-3600)
        self.add('short',duration=20)
        self.q.scan(self.cfg)
        self.q.scan(self.cfg)
        self.assertEqual(len(self.q.rows()),1)
    def test_auto_schedule_and_confirmed_publish(self):
        self.active()
        self.add('a')
        self.q.scan(self.cfg)
        self.q.tick(self.cfg,self.buffer,self.cloud)
        self.assertEqual(self.q.rows()[0]['state'],'SCHEDULED')
        self.cloud.cleanup.assert_not_called()
        self.q.tick(self.cfg,self.buffer,self.cloud)
        self.assertEqual(self.q.rows()[0]['state'],'PUBLISHED')
        self.assertEqual(self.q.rows()[0]['cleaned'],1)
        self.buffer.create.assert_called_once()
    def test_ambiguous_request_holds_and_never_duplicates(self):
        self.active()
        self.add('a')
        self.q.scan(self.cfg)
        self.buffer.create.side_effect=TimeoutError()
        self.q.tick(self.cfg,self.buffer,self.cloud)
        self.assertEqual(self.q.rows()[0]['state'],'HOLD')
        self.q.recover()
        self.q.tick(self.cfg,self.buffer,self.cloud)
        self.buffer.create.assert_called_once()
        self.cloud.cleanup.assert_not_called()
    def test_crash_recovery(self):
        self.active()
        self.add('a')
        self.q.scan(self.cfg)
        self.q.update('a','SUBMITTING',submitted=time.time())
        self.q.recover()
        self.assertEqual(self.q.rows()[0]['state'],'HOLD')
        self.q.tick(self.cfg,self.buffer,self.cloud)
        self.buffer.create.assert_not_called()
    def test_network_failure_before_submission_retries(self):
        self.active()
        self.add('a')
        self.q.scan(self.cfg)
        self.buffer.check.side_effect=ConnectionError()
        self.q.tick(self.cfg,self.buffer,self.cloud)
        self.assertEqual(self.q.rows()[0]['state'],'READY')
        self.assertGreater(self.q.rows()[0]['next_try'],time.time())
        self.buffer.create.assert_not_called()
    def test_revoked_consent(self):
        self.active()
        self.add('a')
        self.q.scan(self.cfg)
        save_config(self.home,{**self.cfg,'allowed_sources':[]})
        self.q.tick(self.cfg,self.buffer,self.cloud)
        self.cloud.host.assert_not_called()
    def test_modified_video_never_uploaded(self):
        self.active()
        self.add('a')
        self.q.scan(self.cfg)
        (self.source/'clips'/'a.mp4').write_bytes(b'changed')
        self.q.tick(self.cfg,self.buffer,self.cloud)
        self.assertEqual(self.q.rows()[0]['state'],'INVALID')
        self.cloud.host.assert_not_called()
    def test_rendering_priority(self):
        self.active()
        self.add('a')
        self.q.scan(self.cfg)
        self.db.execute("INSERT INTO jobs VALUES('RENDERING')")
        self.db.commit()
        self.q.tick(self.cfg,self.buffer,self.cloud)
        self.cloud.host.assert_not_called()
    def test_minimum_interval(self):
        self.active()
        self.add('a')
        self.add('b')
        self.q.scan(self.cfg)
        self.q.tick(self.cfg,self.buffer,self.cloud)
        self.q.tick(self.cfg,self.buffer,self.cloud)
        self.buffer.create.assert_called_once()
    def test_path_escape(self):
        with self.assertRaises(ValueError):clip_path(self.source,'../secret.mp4')
    def test_config_permissions(self):
        (self.home/'config.json').chmod(0o644)
        with self.assertRaises(ValueError):read_config(self.home)

if __name__=='__main__':
    unittest.main()
