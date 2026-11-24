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
        self.db.execute('INSERT INTO clips VALUES(?,?,?,?,?,?,?)',(i,name,'Título',score,duration,time.time(),'Streamer'))
        self.db.commit()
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
