import tempfile
import unittest
from pathlib import Path

from publisher_local.hybrid_sync import HybridOutbox
from publisher_local.hybrid_client import HybridClient
from urllib.error import HTTPError
from unittest.mock import patch


class HybridOutboxTests(unittest.TestCase):
    def test_delete_does_not_treat_unknown_route_as_idempotent_success(self):
        client=HybridClient("https://hybrid.example.test","x"*32)
        response=HTTPError("https://hybrid.example.test/api/hybrid/candidates/"+"a"*32+"/delete",404,"Not Found",{},None)
        with patch("publisher_local.hybrid_client.urlopen",side_effect=response):
            with self.assertRaisesRegex(Exception,"HTTP_404"):
                client.delete_candidate("a"*32)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.outbox = HybridOutbox(Path(self.tmp.name) / "hybrid.sqlite3")

    def tearDown(self):
        self.outbox.close()
        self.tmp.cleanup()

    def test_old_attempt_counter_migrates_sent_polls_separately(self):
        import sqlite3
        path=Path(self.tmp.name)/"legacy.sqlite3"
        with sqlite3.connect(path) as db:
            db.execute("""CREATE TABLE hybrid_events(
                event_id TEXT PRIMARY KEY,clip_id TEXT,action TEXT,digest TEXT,revision INTEGER,
                payload_json TEXT,state TEXT,attempts INTEGER,created REAL,updated REAL,
                next_attempt REAL,lease_until REAL,last_error TEXT,result_json TEXT,sent_at REAL,
                source_manifest_json TEXT,stage TEXT,bytes_transferred INTEGER,prep_ms INTEGER,
                upload_ms INTEGER,gemini_wait_ms INTEGER,manual_retry INTEGER)""")
            db.execute("INSERT INTO hybrid_events VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("a"*32,"b"*32,"ANALYZE","c"*64,1,"{}","SENT",7,1,2,3,0,"","",1,"","gemini",0,0,0,0,0))
            db.execute("INSERT INTO hybrid_events VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("d"*32,"e"*32,"ANALYZE","f"*64,1,"{}","RETRY",3,1,2,3,0,"","",0,"","uploading",0,0,0,0,0))
        migrated=HybridOutbox(path)
        try:
            rows={row['event_id']:row for row in migrated.db.execute("SELECT event_id,attempts,polls,failure_attempts FROM hybrid_events")}
            self.assertEqual(tuple(rows["a"*32][key] for key in ("attempts","polls","failure_attempts")),(7,7,0))
            self.assertEqual(tuple(rows["d"*32][key] for key in ("attempts","polls","failure_attempts")),(3,0,3))
        finally:migrated.close()

    def test_identical_candidate_is_one_durable_event(self):
        first = self.outbox.enqueue_analysis("a" * 32, "b" * 64, 1, {"source": "Termux"}, now=1)
        second = self.outbox.enqueue_analysis("a" * 32, "b" * 64, 1, {"source": "Termux"}, now=1)
        self.assertEqual(first, second)
        self.assertEqual(len(self.outbox.pending(now=100)), 1)

    def test_candidate_metadata_change_advances_revision(self):
        first = self.outbox.enqueue_candidate("a" * 32, "b" * 64, {"title": "Um"}, now=1)
        second = self.outbox.enqueue_candidate("a" * 32, "b" * 64, {"title": "Dois"}, now=2)
        self.assertNotEqual(first, second)
        pending = self.outbox.pending(now=2)
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["revision"], 2)

    def test_new_revision_replaces_old_analysis_and_rejects_stale_result(self):
        event = self.outbox.enqueue_analysis("a" * 32, "b" * 64, 1, {"source": "Termux"}, now=1)
        self.outbox.complete_analysis(event, "b" * 64, 1, {"title": "antigo"})
        updated = self.outbox.enqueue_analysis("a" * 32, "c" * 64, 2, {"source": "Termux"}, now=1)
        self.assertNotEqual(event, updated)
        self.assertFalse(self.outbox.complete_analysis(event, "b" * 64, 1, {"title": "obsoleto"}))
        self.assertEqual(self.outbox.pending(now=100)[0]["digest"], "c" * 64)

    def test_tombstone_cancels_analysis_and_cannot_be_replaced_by_late_result(self):
        event = self.outbox.enqueue_analysis("a" * 32, "b" * 64, 1, {"source": "Termux"}, now=1)
        self.outbox.tombstone("a" * 32, now=50)
        self.assertFalse(self.outbox.complete_analysis(event, "b" * 64, 1, {"title": "tardio"}))
        self.assertEqual(self.outbox.pending(now=50)[0]["action"], "DELETE")

    def test_uploaded_candidate_is_polled_without_reuploading(self):
        event = self.outbox.enqueue_analysis("a" * 32, "b" * 64, 1, {}, now=1)
        self.assertTrue(self.outbox.mark_attempt(event, now=1))
        self.outbox.mark_sent(event, now=1, poll_after=30)
        self.assertEqual(self.outbox.pending(now=29), [])
        self.assertEqual(self.outbox.due_sent(now=31)[0]["event_id"], event)
        self.assertTrue(self.outbox.mark_attempt(event, now=31))
        self.outbox.defer_sent(event, now=31, poll_after=30)
        self.assertEqual(self.outbox.due_sent(now=60), [])
        self.assertEqual(self.outbox.due_sent(now=61)[0]["event_id"], event)

    def test_polling_does_not_consume_upload_failure_attempts(self):
        event=self.outbox.enqueue_analysis("a"*32,"b"*64,1,{},now=1)
        self.outbox.mark_attempt(event,now=1)
        self.outbox.mark_sent(event,now=1,poll_after=1)
        for now in range(6,36,5):
            self.assertTrue(self.outbox.mark_attempt(event,now=now))
            self.outbox.defer_sent(event,now=now,poll_after=5)
        row=self.outbox.db.execute("SELECT attempts,polls,state FROM hybrid_events WHERE event_id=?",(event,)).fetchone()
        self.assertEqual((row['attempts'],row['polls'],row['state']),(1,6,'SENT'))

    def test_pending_actions_alternate_when_both_are_ready(self):
        self.outbox.tombstone("a"*32,now=1)
        analysis=self.outbox.enqueue_analysis("b"*32,"c"*64,1,{},now=1)
        first=self.outbox.pending(now=2)[0]
        self.assertEqual(first['action'],'DELETE')
        self.outbox.mark_attempt(first['event_id'],now=2)
        self.outbox.retry(first['event_id'],now=2,error='offline')
        second=self.outbox.pending(now=20)[0]
        self.assertEqual(second['event_id'],analysis)

    def test_tombstone_removes_only_that_clips_cached_proxy(self):
        first=self.outbox.enqueue_candidate("a"*32,"b"*64,{"title":"one"},now=1)
        second=self.outbox.enqueue_candidate("c"*32,"d"*64,{"title":"two"},now=1)
        directory=Path(self.tmp.name)/"hybrid-proxy";directory.mkdir()
        first_proxy=directory/(first+".mp4");second_proxy=directory/(second+".mp4")
        first_proxy.write_bytes(b"one");second_proxy.write_bytes(b"two")
        self.outbox.tombstone("a"*32,now=2)
        self.assertFalse(first_proxy.exists())
        self.assertTrue(second_proxy.exists())

    def test_failed_deletion_can_be_retried_without_clearing_tombstone(self):
        event=self.outbox.tombstone("a"*32,now=1)
        for i in range(self.outbox.MAX_ATTEMPTS):
            self.outbox.mark_attempt(event,now=10+i*1000)
            self.outbox.retry(event,now=10+i*1000,error="offline")
        self.assertEqual(self.outbox.summary()["pending_deletions"],1)
        self.assertEqual(self.outbox.retry_failed_deletions(now=5000),1)
        retried=self.outbox.db.execute("SELECT attempts,failure_attempts FROM hybrid_events WHERE event_id=?",(event,)).fetchone()
        self.assertEqual((retried['attempts'],retried['failure_attempts']),(self.outbox.MAX_ATTEMPTS,0))
        self.assertEqual(self.outbox.pending(now=5000)[0]["event_id"],event)
        self.assertIsNone(self.outbox.enqueue_analysis("a"*32,"b"*64,1,{},now=5000))

    def test_retry_uses_bounded_backoff_and_survives_reopen(self):
        event = self.outbox.enqueue_analysis("a" * 32, "b" * 64, 1, {}, now=100)
        self.outbox.mark_attempt(event, now=100)
        delay = self.outbox.retry(event, now=100, error="timeout")
        self.assertEqual(delay, 5)
        self.assertEqual(self.outbox.pending(now=104), [])
        self.outbox.close()
        self.outbox = HybridOutbox(Path(self.tmp.name) / "hybrid.sqlite3")
        self.assertEqual(len(self.outbox.pending(now=105)), 1)


if __name__ == "__main__":
    unittest.main()
