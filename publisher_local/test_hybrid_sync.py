import tempfile
import unittest
from pathlib import Path

from publisher_local.hybrid_sync import HybridOutbox


class HybridOutboxTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.outbox = HybridOutbox(Path(self.tmp.name) / "hybrid.sqlite3")

    def tearDown(self):
        self.outbox.close()
        self.tmp.cleanup()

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
