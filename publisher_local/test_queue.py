import contextlib
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from publisher_local.queue_local import Queue,connect_source,clip_path

class TestLocalQueue(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.source=Path(self.tmp.name)/'source'
        self.home=Path(self.tmp.name)/'queue'
        (self.source/'clips').mkdir(parents=True)
        self.db=sqlite3.connect(self.source/'next.sqlite3')
        self.db.execute('CREATE TABLE clips(id TEXT,filename TEXT,title TEXT,score REAL,duration REAL,created REAL,source_name TEXT)')
        self.q=Queue(self.home,self.source)
    def tearDown(self):
        self.q.db.close()
        self.db.close()
        self.tmp.cleanup()
    def add(self,i,score=90,duration=90,data=None):
        name=i+'.mp4'
        (self.source/'clips'/name).write_bytes(data or i.encode())
        self.db.execute('INSERT INTO clips(id,filename,title,score,duration,created,source_name) VALUES(?,?,?,?,?,?,?)',(i,name,'Título',score,duration,time.time(),'Streamer'))
        self.db.commit()
    def test_manual_live_recovers_streamer_from_exact_job(self):
        self.add('one')
        self.db.execute("ALTER TABLE clips ADD COLUMN job_id TEXT")
        self.db.execute("UPDATE clips SET source_name='',job_id='j1'")
        self.db.execute("CREATE TABLE jobs(id TEXT,url TEXT)")
        self.db.executemany("INSERT INTO jobs VALUES(?,?)",[('j1','https://kick.com/gabepeixe'),('j2','https://kick.com/outro')])
        self.db.commit()
        self.q.scan()
        self.assertEqual(self.q.rows()[0]['source_name'],'gabepeixe')
        self.assertEqual(self.q.rows()[0]['source_platform'],'kick')
        self.q.db.execute("UPDATE clips SET source_name=''")
        self.q.db.commit()
        self.q.scan()
        self.assertEqual(self.q.rows()[0]['source_name'],'gabepeixe')
    def test_scan_backfills_identity_for_existing_publisher_rows_older_than_queue_start(self):
        from publisher_local.queue_local import digest
        self.add('old')
        self.db.execute("ALTER TABLE clips ADD COLUMN job_id TEXT")
        self.db.execute("ALTER TABLE clips ADD COLUMN source_platform TEXT")
        self.db.execute("UPDATE clips SET job_id='manual-job',source_name='',source_platform='',created=1")
        self.db.execute("CREATE TABLE jobs(id TEXT,url TEXT,platform TEXT)")
        self.db.execute("INSERT INTO jobs VALUES('manual-job','https://twitch.tv/StreamerOne','twitch')")
        self.db.commit()
        media=self.source/'clips'/'old.mp4';sha=digest(media)
        self.q.db.execute("INSERT INTO clips(id,filename,digest,score,duration,caption,created,source_name,source_platform) VALUES(?,?,?,?,?,?,?,?,?)",
                          ('old','old.mp4',sha,90,90,'caption',1,'',''))
        self.q.db.commit();self.q.scan()
        row=self.q.db.execute("SELECT source_name,source_platform FROM clips WHERE id='old'").fetchone()
        self.assertEqual(tuple(row),('StreamerOne','twitch'))

    def test_channel_url_never_guesses_video_id(self):
        from publisher_local.queue_local import channel_name_from_url
        for url in ('https://youtube.com/watch?v=abc','https://youtu.be/abc','https://kick.com/video/abc','https://kick.com.evil.example/gabepeixe','https://twitch.tv/videos/123'):
            self.assertEqual(channel_name_from_url(url),'')
        self.assertEqual(channel_name_from_url('https://www.tiktok.com/@streamer/live'),'streamer')
    def test_readonly(self):
        with contextlib.closing(connect_source(self.source)) as c:
            with self.assertRaises(sqlite3.OperationalError):c.execute('DELETE FROM clips')
    def test_filter_and_dedup(self):
        self.add('one',data=b'abc')
        self.add('two',data=b'abc')
        self.add('low',score=80)
        self.add('short',duration=10)
        self.q.scan()
        self.q.scan()
        self.assertEqual(len(self.q.rows()),1)
    def test_hybrid_candidate_enters_outbox_only_after_explicit_media_consent(self):
        from publisher_local.hybrid_client import save_config
        from publisher_local.hybrid_sync import HybridOutbox
        save_config(self.home,"http://127.0.0.1:8766","x"*20,True,True)
        self.add("a"*32,data=b"candidate-video")
        self.q.scan()
        outbox=HybridOutbox(self.home/"queue.sqlite3")
        try:
            pending=outbox.pending(now=time.time()+1)
            self.assertEqual(len(pending),1)
            self.assertEqual(pending[0]["clip_id"],"a"*32)
        finally:outbox.close()

    def test_five_minute_clips_and_accepted_tail(self):
        self.db.execute("ALTER TABLE clips ADD COLUMN capture_accepted INTEGER DEFAULT 0")
        self.add('long',duration=300)
        self.add('tail',duration=25)
        self.add('short',duration=10)
        self.add('too_long',duration=302)
        self.db.execute("UPDATE clips SET capture_accepted=1 WHERE id='tail'")
        self.db.commit()
        self.q.scan()
        self.assertEqual({r['id'] for r in self.q.rows()},{'long','tail'})

    def test_requires_approval(self):
        self.add('one')
        self.q.scan()
        self.assertFalse(self.q.summary()['automatic_publication'])
        with self.assertRaises(ValueError):self.q.export('one')
        self.q.approve('one')
        self.assertEqual(self.q.export('one')['publication'],'NOT_SENT')
    def test_changed_video(self):
        self.add('one')
        self.q.scan()
        self.q.approve('one')
        (self.source/'clips'/'one.mp4').write_bytes(b'changed')
        with self.assertRaises(ValueError):self.q.export('one')
    def test_path_escape(self):
        with self.assertRaises(ValueError):clip_path(self.source,'../secret.mp4')
    def test_persistence(self):
        self.add('one')
        self.q.scan()
        self.q.approve('one')
        self.q.db.close()
        self.q=Queue(self.home,self.source)
        self.assertEqual(self.q.rows()[0]['state'],'READY')

if __name__=='__main__':unittest.main()
