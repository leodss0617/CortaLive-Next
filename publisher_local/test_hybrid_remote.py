import hashlib
import tempfile
import unittest
from pathlib import Path

from publisher_local.hybrid_remote import HybridRemoteStore


class HybridRemoteStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = HybridRemoteStore(Path(self.tmp.name))
        self.ident = "a" * 32
        self.media = b"synthetic-proxy-video"
        self.digest = hashlib.sha256(self.media).hexdigest()
        self.metadata = {"title": "Trecho factual", "source_name": "Streamer",
                         "score": 92, "duration": 90, "transcript": "fala",
                         "source_job_id": "capture-source-id", "sequence_start": 184.5,
                         "sequence_connection": "capture-connection-id"}

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_upload_is_idempotent_and_same_id_keeps_one_media_copy(self):
        first = self.store.accept_candidate(self.ident, self.media, self.digest, 1, self.metadata, now=10)
        second = self.store.accept_candidate(self.ident, self.media, self.digest, 1, self.metadata, now=11)
        self.assertEqual(first["state"], "PENDING")
        self.assertEqual(second["state"], "PENDING")
        self.assertEqual(first["media_path"], second["media_path"])
        self.assertEqual(len(list((Path(self.tmp.name) / "hybrid-proxy").glob("*.mp4"))), 1)

    def test_tombstone_removes_only_managed_proxy_and_blocks_late_upload(self):
        accepted = self.store.accept_candidate(self.ident, self.media, self.digest, 1, self.metadata, now=10)
        self.assertTrue(self.store.tombstone(self.ident, now=12))
        self.assertFalse(Path(accepted["media_path"]).exists())
        self.assertIsNone(self.store.accept_candidate(self.ident, self.media, self.digest, 2, self.metadata, now=13))
        self.assertEqual(self.store.get(self.ident)["state"], "DELETED")


    def test_accepted_proxy_is_registered_as_a_worker_only_source_clip(self):
        from publisher_local.hybrid_remote import register_source_clip, remove_source_clip
        self.store.accept_candidate(self.ident, self.media, self.digest, 1, self.metadata, now=10)
        accepted = self.store.get(self.ident)
        data = Path(self.tmp.name)
        (data / "clips").mkdir(exist_ok=True)
        db = __import__("sqlite3").connect(data / "next.sqlite3")
        db.executescript("""
          CREATE TABLE jobs(id TEXT PRIMARY KEY,url TEXT,platform TEXT,state TEXT,message TEXT,
            created REAL,updated REAL,segments INTEGER,seconds REAL,stop INTEGER);
          CREATE TABLE clips(id TEXT PRIMARY KEY,job_id TEXT,filename TEXT,title TEXT,score REAL,
            duration REAL,created REAL,transcript TEXT,source_name TEXT,source_platform TEXT,
            sequence_start REAL,sequence_connection TEXT);
        """)
        db.commit()
        db.close()
        item = register_source_clip(data, self.ident, accepted)
        db = __import__("sqlite3").connect(data / "next.sqlite3")
        row = db.execute("SELECT job_id,filename,source_name FROM clips WHERE id=?", (self.ident,)).fetchone()
        sequence = db.execute("SELECT sequence_start,sequence_connection FROM clips WHERE id=?", (self.ident,)).fetchone()
        db.close()
        expected_job = "hybrid" + hashlib.sha256(b"capture-source-id").hexdigest()[:32]
        self.assertEqual(row, (expected_job, "hybrid-" + self.ident + "-" + self.digest[:12] + ".mp4", "Streamer"))
        self.assertEqual(sequence, (184.5, "capture-connection-id"))
        self.assertTrue((data / "clips" / item["filename"]).is_file())
        from publisher_local.queue_local import Queue
        queue=Queue(data/"publisher",data)
        try:
            queued=queue.db.execute("SELECT id,state FROM clips WHERE id=?",(self.ident,)).fetchone()
            self.assertEqual(tuple(queued),(self.ident,"REVIEW"))
        finally:queue.db.close()
        self.assertTrue(remove_source_clip(data, self.ident))
        self.assertFalse((data / "clips" / item["filename"]).exists())

    def test_new_revision_updates_registered_metadata_without_duplicate_media(self):
        from publisher_local.hybrid_remote import register_source_clip
        self.store.accept_candidate(self.ident,self.media,self.digest,1,self.metadata,now=10)
        data=Path(self.tmp.name)
        (data/"clips").mkdir(exist_ok=True)
        db=__import__("sqlite3").connect(data/"next.sqlite3")
        db.executescript("""
          CREATE TABLE jobs(id TEXT PRIMARY KEY,url TEXT,platform TEXT,state TEXT,message TEXT,
            created REAL,updated REAL,segments INTEGER,seconds REAL,stop INTEGER);
          CREATE TABLE clips(id TEXT PRIMARY KEY,job_id TEXT,filename TEXT,title TEXT,score REAL,
            duration REAL,created REAL,transcript TEXT,source_name TEXT,source_platform TEXT,
            sequence_start REAL,sequence_connection TEXT);
        """)
        db.commit();db.close()
        first=self.store.get(self.ident);register_source_clip(data,self.ident,first)
        revised=dict(self.metadata,title="Título revisado")
        self.store.accept_candidate(self.ident,self.media,self.digest,2,revised,now=20)
        current=self.store.get(self.ident);register_source_clip(data,self.ident,current)
        db=__import__("sqlite3").connect(data/"next.sqlite3")
        rows=db.execute("SELECT filename,title FROM clips WHERE id=?",(self.ident,)).fetchall()
        db.close()
        self.assertEqual(rows,[("hybrid-"+self.ident+"-"+self.digest[:12]+".mp4","Título revisado")])
        self.assertEqual(len(list((data/"clips").glob("*.mp4"))),1)

    def test_mismatched_digest_is_rejected_without_storing_media(self):
        with self.assertRaises(ValueError):
            self.store.accept_candidate(self.ident, self.media, "0" * 64, 1, self.metadata, now=10)
        self.assertEqual(list((Path(self.tmp.name) / "hybrid-proxy").glob("*.mp4")), [])


if __name__ == "__main__":
    unittest.main()
