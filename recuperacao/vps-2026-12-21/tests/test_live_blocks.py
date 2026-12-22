from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from core.live_blocks import LiveBlocks, TARGET_SECONDS, MAX_SECONDS, evidence, read_summary


def ingest(block, rows, until, score=40, connection="a", step=20, centers=(), floor=85):
    while len(rows)*step < until:
        rows.append({"dur":step, "score":score, "connection":connection})
        block.advance(rows, len(rows)*step, centers, floor)


class LiveBlockTests(TestCase):
    def test_continuous_twenty_hour_recording_with_bounded_history(self):
        with TemporaryDirectory() as tmp:
            b = LiveBlocks(tmp)
            rows = []
            ingest(b, rows, 20*3600)
            self.assertEqual(b.number, 41)
            self.assertEqual(b.start, 20*3600)
            records = b.snapshot()["recent_closed"]
            self.assertEqual(len(records), 32)
            self.assertTrue(all(r["end_seconds"]-r["start_seconds"] == TARGET_SECONDS for r in records))
            self.assertTrue(all(a["end_seconds"] == c["start_seconds"] for a,c in zip(records,records[1:])))
            self.assertEqual(len(rows), 20*3600//20)

    def test_interesting_moment_extends_then_closes_after_sustained_decay(self):
        with TemporaryDirectory() as tmp:
            rows = []
            b = LiveBlocks(tmp)
            ingest(b, rows, 1740)
            ingest(b, rows, 1800, score=92)
            self.assertEqual(b.phase, "extending")
            self.assertEqual(b.number, 1)
            ingest(b, rows, 1820, score=30)
            self.assertEqual(b.phase, "extending")
            ingest(b, rows, 1840, score=30)
            self.assertEqual(b.start, 1840)
            self.assertEqual(b.closed[-1]["reason"], "resolved")
            self.assertFalse(b.closed[-1]["carry_story"])

    def test_limit_rolls_and_carries_story_without_resetting_queue_centers(self):
        with TemporaryDirectory() as tmp:
            rows = []
            b = LiveBlocks(tmp)
            marker = ("story_resume", 2380., 92)
            centers = {marker, 7}
            ingest(b, rows, MAX_SECONDS, score=91, centers=centers)
            self.assertEqual(b.start, MAX_SECONDS)
            self.assertEqual(b.closed[-1]["reason"], "limit")
            self.assertTrue(b.carry)
            self.assertEqual(centers, {marker,7})
            b.save()
            c = LiveBlocks(tmp, MAX_SECONDS)
            self.assertEqual(c.snapshot(), b.snapshot())

    def test_single_peak_or_an_unavailable_connection_cannot_extend(self):
        with TemporaryDirectory() as tmp:
            rows = []
            b = LiveBlocks(tmp)
            ingest(b, rows, 1780)
            ingest(b, rows, 1800, score=100)
            self.assertEqual(b.closed[-1]["reason"], "target")
            self.assertEqual(evidence([{"dur":20,"score":99,"connection":"a"},
                                       {"dur":20,"score":99,"connection":"b"}],
                                       40,40,(),85), "unknown")

    def test_uses_configured_floor_and_missing_evidence_is_neutral(self):
        rows = [{"dur":20,"score":92,"connection":"a"}]*3
        self.assertEqual(evidence(rows,60,60,(),93), "unknown")
        self.assertEqual(evidence(rows,60,60,(),92), "active")
        self.assertEqual(evidence([],60,60,(),85), "unknown")

    def test_terminal_and_resume_preserve_progress(self):
        with TemporaryDirectory() as tmp:
            b=LiveBlocks(tmp, 95)
            b.finish(95, "stopped");b.save()
            out=read_summary(tmp)
            self.assertEqual(out["current"]["phase"], "finished")
            self.assertEqual(out["recent_closed"][-1]["end_seconds"],95)
            next=LiveBlocks(tmp,95)
            self.assertEqual(next.start,95)
            self.assertEqual(next.number,2)
            (Path(tmp)/"live-blocks.json").write_text("{", encoding="utf-8")
            self.assertIsNone(read_summary(tmp))

    def test_crossing_in_one_media_segment_never_shifts_absolute_time(self):
        with TemporaryDirectory() as tmp:
            b=LiveBlocks(tmp)
            rows=[]
            ingest(b, rows, 1790, step=27)
            self.assertEqual(b.closed[-1]["end_seconds"],1800)
            self.assertEqual(b.last,1809)
            self.assertEqual(b.snapshot()["current"]["elapsed_seconds"],9)
