import hashlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from publisher_local.hybrid_client import save_config
from publisher_local.hybrid_sync import HybridOutbox
from publisher_local.hybrid_sync_worker import enqueue_source_candidate, sync_once
from publisher_local.queue_local import Queue


class HybridRetryTests(unittest.TestCase):
    def test_manual_capture_metadata_is_sent_with_early_hybrid_candidate(self):
        from core.render_queue_v28 import _enqueue_hybrid_source
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);source=root/"source";home=root/"queue"
            segment=source/"sessions"/("a"*32)/"connection"/"seg_000001.ts"
            segment.parent.mkdir(parents=True);segment.write_bytes(b"stable synthetic segment")
            q=Queue(home,source);save_config(home,"https://vps.example.com","private-pairing-token",True,True);q.db.close()
            class Engine:
                DATA=source
                @staticmethod
                def qry(sql,params=(),one=False):
                    if 'channel_streams' in sql:return None
                    if 'FROM jobs' in sql:return {'url':'https://kick.com/Gaules','platform':'kick'}
                    return None
            ident="b"*32
            with patch.dict('os.environ',{'CORTALIVE_PUBLISHER_HOME':str(home)}):
                _enqueue_hybrid_source(Engine,ident,"a"*32,[segment],0,90,90)
            outbox=HybridOutbox(home/"queue.sqlite3")
            try:
                event=outbox.db.execute("SELECT payload_json FROM hybrid_events WHERE clip_id=?",(ident,)).fetchone()
                payload=__import__('json').loads(event[0])
                self.assertEqual((payload.get('source_name'),payload.get('source_platform'),payload.get('source_job_id')),
                                 ('Gaules','kick',"a"*32))
            finally:outbox.close()

    def test_proxy_timeout_is_stage_specific_retry_and_manual_retry_keeps_identity(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            home, source = root / "queue", root / "source"
            segment = source / "sessions" / "job" / "connection" / "seg_000001.ts"
            segment.parent.mkdir(parents=True)
            segment.write_bytes(b"stable synthetic segment")
            q = Queue(home, source)
            save_config(home, "https://vps.example.com", "private-pairing-token", True, True)
            ident = "f" * 32
            enqueue_source_candidate(q, ident, [segment], 0, 90,
                                     {"title": "Momento", "score": 90,
                                      "duration": 90, "media_consent": True}, now=1)
            outbox = HybridOutbox(home / "queue.sqlite3")
            event_id = outbox.db.execute(
                "SELECT event_id FROM hybrid_events WHERE clip_id=?", (ident,)
            ).fetchone()[0]
            try:
                with patch("publisher_local.hybrid_sync_worker.shutil.which", return_value="/synthetic/ffmpeg"), \
                     patch("publisher_local.hybrid_sync_worker.subprocess.run",
                           side_effect=__import__("subprocess").TimeoutExpired("ffmpeg", 180)):
                    result = sync_once(q, client=object(), now=2)
                self.assertEqual(result, "HYBRID_RETRY_QUEUED")
                row = outbox.db.execute(
                    "SELECT event_id,state,attempts,last_error FROM hybrid_events WHERE clip_id=?", (ident,)
                ).fetchone()
                self.assertEqual(tuple(row), (event_id, "RETRY", 1, "PREPARE_TIMEOUT"))
                metric=outbox.db.execute("SELECT prep_ms FROM hybrid_events WHERE event_id=?",(event_id,)).fetchone()
                self.assertGreaterEqual(metric[0],0)
                self.assertEqual(outbox.retry_failed_analysis(ident, now=30), 0)
                outbox.fail(event_id, "PREPARE_TIMEOUT", now=31)
                self.assertEqual(outbox.retry_failed_analysis(ident, now=32), 1)
                retried = outbox.db.execute(
                    "SELECT event_id,state,attempts,last_error FROM hybrid_events WHERE clip_id=?", (ident,)
                ).fetchone()
                self.assertEqual(tuple(retried), (event_id, "PENDING", 1, ""))
            finally:
                outbox.close()
                q.db.close()


class ResumablePartTests(unittest.TestCase):
    def test_parts_stream_to_disk_validate_hash_and_finalize_in_order(self):
        from publisher_local.hybrid_remote import HybridRemoteStore
        with tempfile.TemporaryDirectory() as temporary:
            store = HybridRemoteStore(temporary)
            ident, source_digest, revision = "a" * 32, "b" * 64, 1
            store.PART_BYTES = 10
            content = [b"0123456789", b"abc"]
            try:
                for index, part in enumerate(content):
                    accepted = store.accept_part(
                        ident, source_digest, revision, index, len(content),
                        sum(map(len, content)), hashlib.sha256(part).hexdigest(), io.BytesIO(part), len(part),
                        now=1 + index)
                    self.assertTrue(accepted)
                self.assertTrue(store.accept_part(
                    ident, source_digest, revision, 0, len(content), sum(map(len, content)),
                    hashlib.sha256(content[0]).hexdigest(), io.BytesIO(content[0]), len(content[0]), now=4))
                media_hash = hashlib.sha256(b"".join(content)).hexdigest()
                metadata = {"source_digest": source_digest, "media_consent": True,
                            "title": "Trecho", "score": 90, "duration": 90}
                candidate = store.finalize_parts(ident, source_digest, revision, len(content),
                                                 sum(map(len, content)), media_hash, metadata, now=5)
                self.assertEqual(Path(candidate["media_path"]).read_bytes(), b"".join(content))
                self.assertEqual(store.upload_progress(ident, source_digest, revision, now=6)["complete"], True)
            finally:
                store.close()

    def test_managed_media_budget_rejects_before_registration(self):
        from publisher_local.hybrid_remote import HybridRemoteStore
        with tempfile.TemporaryDirectory() as temporary:
            store=HybridRemoteStore(temporary);store.PART_BYTES=10;store.MAX_MANAGED_BYTES=19
            part=b"0123456789";ident="c"*32;source_digest="d"*64
            try:
                store.accept_part(ident,source_digest,1,0,1,len(part),hashlib.sha256(part).hexdigest(),io.BytesIO(part),len(part),now=1)
                with self.assertRaisesRegex(BlockingIOError,"Orçamento"):
                    store.finalize_parts(ident,source_digest,1,1,len(part),hashlib.sha256(part).hexdigest(),
                        {"source_digest":source_digest,"media_consent":True,"title":"T","score":90,"duration":90},now=2)
            finally:store.close()

    def test_part_digest_mismatch_is_rejected_without_partial_file(self):
        from publisher_local.hybrid_remote import HybridRemoteStore
        with tempfile.TemporaryDirectory() as temporary:
            store = HybridRemoteStore(temporary)
            try:
                with self.assertRaisesRegex(ValueError, "Hash da parte"):
                    store.accept_part("a" * 32, "b" * 64, 1, 0, 1, 4,
                                      "0" * 64, io.BytesIO(b"data"), 4, now=1)
            finally:
                store.close()


class ChunkedClientTests(unittest.TestCase):
    def test_client_streams_bounded_parts_and_skips_parts_on_retry(self):
        import http.server
        import json
        import threading
        from publisher_local.hybrid_client import HybridClient
        payload = {"source_digest": "b" * 64, "media_consent": True,
                   "title": "Trecho", "score": 90, "duration": 90}
        state = {"parts": {}, "posts": [], "complete": False, "bad_hash": False, "fail_once": True, "attempts": {}}
        ident = "a" * 32
        class Server(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if "/upload" in self.path:
                    body=json.dumps({"complete":state["complete"],"parts":state["parts"]}).encode()
                else:
                    body=json.dumps({"clip_id":ident,"digest":"c"*64,"revision":1,"state":"QUEUED"}).encode()
                self.send_response(200);self.send_header("Content-Length",str(len(body)));self.end_headers();self.wfile.write(body)
            def do_POST(self):
                size=int(self.headers["Content-Length"]);data=self.rfile.read(size)
                if "/parts/" in self.path:
                    index=int(self.path.rsplit("/",1)[1]);digest=hashlib.sha256(data).hexdigest()
                    state["attempts"][index]=state["attempts"].get(index,0)+1
                    state["bad_hash"] = state["bad_hash"] or digest != self.headers["X-CortaLive-Part-SHA256"]
                    if index==1 and state["fail_once"]:
                        state["fail_once"]=False
                        self.send_response(503);self.send_header("Content-Length","0");self.end_headers();return
                    state["parts"][str(index)]={"sha256":digest,"size":len(data)};state["posts"].append(len(data))
                    body=b"{}"
                else:
                    state["complete"]=True
                    body=json.dumps({"clip_id":ident,"digest:self_digest":self.headers["X-CortaLive-Digest"],"revision":1,"state":"QUEUED"}).replace("digest:self_digest","digest").encode()
                self.send_response(202);self.send_header("Content-Length",str(len(body)));self.end_headers();self.wfile.write(body)
            def log_message(self,*args):pass
        server=http.server.ThreadingHTTPServer(("127.0.0.1",0),Server)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            with tempfile.TemporaryDirectory() as temporary:
                media=Path(temporary)/"candidate.mp4"
                media.write_bytes(b"x"*(HybridClient.PART_BYTES*2+17))
                client=HybridClient(f"http://127.0.0.1:{server.server_port}","private-pairing-token")
                from publisher_local.hybrid_client import HybridTransportError
                with self.assertRaises(HybridTransportError):
                    client.upload_candidate(ident,payload["source_digest"],1,media,payload)
                first=client.upload_candidate(ident,payload["source_digest"],1,media,payload)
                self.assertEqual(state["posts"],[HybridClient.PART_BYTES,HybridClient.PART_BYTES,17])
                self.assertEqual(state["attempts"][0],1)
                self.assertEqual(state["attempts"][1],2)
                self.assertFalse(state["bad_hash"])
                second=client.upload_candidate(ident,payload["source_digest"],1,media,payload)
                self.assertEqual(len(state["posts"]),3)
                self.assertEqual(first["clip_id"],second["clip_id"])
        finally:
            server.shutdown();server.server_close();thread.join(timeout=2)


class RuntimeHealthTests(unittest.TestCase):
    def test_server_stop_waits_for_old_process_and_health_listener(self):
        script = (Path(__file__).parents[1] / "scripts/termux-server.sh").read_text()
        stop = script.split("stop(){", 1)[1].split("\n}", 1)[0]
        self.assertIn("for _ in {1..15}", stop)
        self.assertIn("! healthy && break", stop)
        self.assertIn("if (( same )) || healthy", stop)
        self.assertLess(stop.index("if (( same )) || healthy"), stop.index('rm -f "$PIDFILE"'))

    def test_manual_retry_requires_same_safe_source_and_keeps_clip_id(self):
        from publisher_local.hybrid_sync_worker import retry_failed_analysis
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);home=root/"queue";source=root/"source"
            segment=source/"sessions"/"job"/"segment.ts";segment.parent.mkdir(parents=True);segment.write_bytes(b"stable segment")
            q=Queue(home,source);save_config(home,"https://vps.example.com","private-pairing-token",True,True)
            ident="9"*32;enqueue_source_candidate(q,ident,[segment],0,90,{"title":"x","score":90,"duration":90,"media_consent":True},now=1)
            outbox=HybridOutbox(home/"queue.sqlite3");event_id=outbox.db.execute("SELECT event_id FROM hybrid_events WHERE clip_id=?",(ident,)).fetchone()[0]
            outbox.mark_attempt(event_id,now=2);outbox.fail(event_id,"PREPARE_TIMEOUT",now=3)
            try:
                self.assertEqual(retry_failed_analysis(q,outbox,ident,now=4),1)
                retried=outbox.db.execute("SELECT event_id,state,manual_retry FROM hybrid_events WHERE clip_id=?",(ident,)).fetchone()
                self.assertEqual(tuple(retried),(event_id,"PENDING",1))
                outbox.mark_attempt(event_id,now=5);outbox.fail(event_id,"PREPARE_TIMEOUT",now=6)
                segment.write_bytes(b"changed segment")
                self.assertEqual(retry_failed_analysis(q,outbox,ident,now=7),0)
            finally:outbox.close();q.db.close()

    def test_updater_wait_guard_requires_old_process_and_old_health_to_disappear(self):
        from scripts.termux_runtime_sync import wait_for_runtime_shutdown
        ticks=iter([0.0,0.0,0.5,0.5,1.0,1.0])
        process=iter([True,True,False]);health=iter([True,True,False]);sleeps=[]
        self.assertTrue(wait_for_runtime_shutdown(lambda:next(process),lambda:next(health),
            timeout=2,interval=.5,sleep=sleeps.append,monotonic=lambda:next(ticks)))
        self.assertEqual(sleeps,[.5,.5])
        self.assertFalse(wait_for_runtime_shutdown(lambda:True,lambda:True,
            timeout=0,interval=.25,sleep=lambda _:None,monotonic=lambda:0.0))

    def test_updater_stops_failed_candidate_before_restoring_backup(self):
        script=(Path(__file__).parents[1]/"scripts/update-termux-runtime.sh").read_text()
        cleanup=script.split("cleanup() {",1)[1].split("\n}",1)[0]
        self.assertLess(cleanup.index('termux-server.sh" stop'),cleanup.index('rollback "$LIVE" "$BACKUP"'))
        self.assertIn("wait_for_runtime_shutdown",script)
        self.assertIn("ROLLBACK_BLOCKED",cleanup)

    def test_updater_rejects_stale_runtime_and_missing_hybrid_capability(self):
        from scripts.termux_runtime_sync import validate_runtime_health
        revision="a"*40
        payload={"ok":True,"version":"2.8.1","hybrid_protocol":1,"hybrid_config":True,"revision":revision}
        self.assertTrue(validate_runtime_health(payload,expected_revision=revision))
        self.assertFalse(validate_runtime_health({**payload,"version":"2.7.5"},expected_revision=revision))
        self.assertFalse(validate_runtime_health({**payload,"hybrid_protocol":0},expected_revision=revision))
        self.assertFalse(validate_runtime_health({**payload,"revision":"b"*40},expected_revision=revision))


if __name__ == "__main__":
    unittest.main()
