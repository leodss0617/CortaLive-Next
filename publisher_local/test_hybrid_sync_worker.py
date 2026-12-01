import hashlib
import http.server
import json
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path

from publisher_local.queue_local import Queue
from publisher_local.hybrid_client import HybridClient, save_config
from publisher_local.hybrid_sync import HybridOutbox
from publisher_local.hybrid_sync_worker import sync_once


class HybridSyncWorkerTests(unittest.TestCase):
    def test_disabled_analysis_still_propagates_pending_deletion(self):
        temp=tempfile.TemporaryDirectory()
        root=Path(temp.name);home=root/"queue";source=root/"source"
        source.mkdir();q=Queue(home,source)
        from publisher_local.hybrid_sync import HybridOutbox
        outbox=HybridOutbox(home/"queue.sqlite3");ident="c"*32
        outbox.tombstone(ident,now=1)
        save_config(home,"https://vps.example.com","private-pairing-token",False,False)
        class DeleteClient:
            deleted=[]
            def delete_candidate(self,clip_id):
                self.deleted.append(clip_id);return {"state":"DELETED"}
        client=DeleteClient()
        try:
            result=sync_once(q,client,now=2)
            self.assertEqual(result,"HYBRID_DELETE_SYNCED")
            self.assertEqual(client.deleted,[ident])
            self.assertEqual(outbox.pending(now=3),[])
        finally:
            outbox.close();q.db.close();temp.cleanup()

    def test_missing_ffmpeg_never_uploads_original_source(self):
        import unittest.mock
        from publisher_local.hybrid_sync_worker import _proxy
        from publisher_local.hybrid_sync import HybridOutbox
        temp=tempfile.TemporaryDirectory()
        root=Path(temp.name);home=root/"queue";source=root/"source"
        source.mkdir();original=source/"original.mp4";original.write_bytes(b"small original media")
        q=Queue(home,source)
        outbox=HybridOutbox(home/"queue.sqlite3")
        event={"event_id":"b"*32}
        try:
            with unittest.mock.patch("publisher_local.hybrid_sync_worker.shutil.which",return_value=None):
                with self.assertRaisesRegex(ValueError,"FFmpeg indisponível"):
                    _proxy(q,event,original)
        finally:
            outbox.close();q.db.close();temp.cleanup()

    def test_stable_capture_candidate_uploads_before_final_mp4_exists(self):
        import unittest.mock
        from publisher_local.hybrid_sync_worker import enqueue_source_candidate
        temp=tempfile.TemporaryDirectory();root=Path(temp.name);home=root/'queue';source=root/'source'
        seg=source/'sessions'/'job'/'connection_1'/'seg_000001.ts';seg.parent.mkdir(parents=True);seg.write_bytes(b'stable closed source segment')
        q=Queue(home,source);save_config(home,'https://vps.example.com','private-pairing-token',True,True)
        class Client:
            uploaded=None
            def upload_candidate(self,clip_id,digest,revision,media,payload,progress=None):
                self.uploaded=(clip_id,media.read_bytes(),payload.copy());return {'clip_id':clip_id,'digest':digest,'revision':revision,'state':'QUEUED'}
        client=Client();ident='d'*32
        try:
            event_id=enqueue_source_candidate(q,ident,[seg],0,90,{'title':'Momento','score':90,'duration':90,'media_consent':True},now=1)
            outbox=HybridOutbox(home/'queue.sqlite3')
            event=outbox.pending(now=1)[0]
            self.assertEqual(event['clip_id'],ident)
            self.assertNotIn(str(seg),event['payload_json'])
            self.assertIn(str(seg),event['source_manifest_json'])
            def fake_ffmpeg(command,**kwargs):
                Path(command[-1]).write_bytes(b'proxy')
                return type('R',(),{'returncode':0})()
            with unittest.mock.patch('publisher_local.hybrid_sync_worker.shutil.which',return_value='/synthetic/ffmpeg'), unittest.mock.patch('publisher_local.hybrid_sync_worker.subprocess.run',side_effect=fake_ffmpeg):
                result=sync_once(q,client,now=2)
            self.assertEqual(result,'HYBRID_UPLOAD_SENT')
            self.assertEqual(client.uploaded[0],ident)
            self.assertEqual(client.uploaded[1],b'proxy')
            self.assertFalse((source/'clips'/f'{ident}.mp4').exists())
            outbox.close()
        finally:q.db.close();temp.cleanup()


    def test_pruned_capture_source_falls_back_to_same_final_clip_id(self):
        import unittest.mock
        from publisher_local.hybrid_sync_worker import enqueue_source_candidate
        from publisher_local.queue_local import digest as file_digest
        temp=tempfile.TemporaryDirectory();root=Path(temp.name);home=root/'queue';source=root/'source'
        segment=source/'sessions'/'job'/'connection_1'/'seg_000001.ts'
        segment.parent.mkdir(parents=True);segment.write_bytes(b'old captured source')
        # Use a valid clip id and a synthetic final MP4 distinct from the capture source.
        ident='e'*32;final=source/'clips'/(ident+'.mp4');final.parent.mkdir(parents=True);final.write_bytes(b'synthetic final render')
        q=Queue(home,source);save_config(home,'https://vps.example.com','private-pairing-token',True,True)
        payload={'title':'Momento','score':90,'duration':90,'media_consent':True}
        try:
            enqueue_source_candidate(q,ident,[segment],0,90,payload,now=1)
            q.db.execute('INSERT INTO clips(id,filename,digest,score,duration,caption,created,state,source_name) VALUES(?,?,?,?,?,?,?,?,?)',
                         (ident,final.name,file_digest(final),90,90,'Momento',2,'REVIEW','Canal'));q.db.commit()
            segment.unlink()
            outbox=HybridOutbox(home/'queue.sqlite3')
            class Client:
                uploaded=[]
                def upload_candidate(self,clip_id,media_digest,revision,media,metadata,progress=None):
                    self.uploaded.append((clip_id,media_digest,revision,media.read_bytes(),metadata.copy()))
                    return {'clip_id':clip_id,'digest':media_digest,'revision':revision,'state':'QUEUED'}
            client=Client()
            self.assertEqual(sync_once(q,client,now=3),'HYBRID_SOURCE_FALLBACK_FINAL')
            current=outbox.db.execute('SELECT e.* FROM hybrid_current c JOIN hybrid_events e ON e.event_id=c.event_id WHERE c.clip_id=?',(ident,)).fetchone()
            self.assertEqual(current['clip_id'],ident);self.assertEqual(current['source_manifest_json'],'')
            self.assertEqual(current['digest'],file_digest(final))
            def fake_ffmpeg(command,**kwargs):
                Path(command[-1]).write_bytes(b'synthetic proxy');return type('R',(),{'returncode':0})()
            with unittest.mock.patch('publisher_local.hybrid_sync_worker.shutil.which',return_value='/synthetic/ffmpeg'), \
                 unittest.mock.patch('publisher_local.hybrid_sync_worker.subprocess.run',side_effect=fake_ffmpeg):
                self.assertEqual(sync_once(q,client,now=4),'HYBRID_UPLOAD_SENT')
            self.assertEqual(client.uploaded[0][0],ident)
            self.assertEqual(client.uploaded[0][3],b'synthetic proxy')
            outbox.close()
        finally:q.db.close();temp.cleanup()

    def test_upload_then_poll_applies_same_clip_analysis_without_duplicate(self):
        state={"source_digest":"","revision":0,"uploads":0}
        class Server(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                body=self.rfile.read(int(self.headers["Content-Length"]))
                if self.path.endswith("/complete"):
                    state["uploads"]+=1
                    state["source_digest"]=self.headers["X-CortaLive-Source-Digest"]
                    state["revision"]=int(self.headers["X-CortaLive-Revision"])
                payload=json.dumps({"clip_id":"a"*32,"digest":self.headers.get("X-CortaLive-Source-Digest",state["source_digest"]),
                    "revision":int(self.headers.get("X-CortaLive-Revision",state["revision"])),"state":"QUEUED"}).encode()
                self.send_response(202);self.send_header("Content-Length",str(len(payload)))
                self.end_headers();self.wfile.write(payload)
            def do_GET(self):
                payload=json.dumps({"clip_id":"a"*32,"digest":state["source_digest"],
                  "revision":state["revision"],"state":"DONE",
                  "analysis":{"summary":"evidência observável","titles":["Reação ao lance"]}}).encode()
                self.send_response(200);self.send_header("Content-Length",str(len(payload)))
                self.end_headers();self.wfile.write(payload)
            def log_message(self,*args):pass
        server=http.server.ThreadingHTTPServer(("127.0.0.1",0),Server)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        temp=tempfile.TemporaryDirectory()
        root=Path(temp.name);home=root/"queue";source=root/"source";(source/"clips").mkdir(parents=True)
        clip=b"synthetic source clip"
        (source/"clips"/"a.mp4").write_bytes(clip)
        db=sqlite3.connect(source/"next.sqlite3")
        db.execute("CREATE TABLE clips(id TEXT,filename TEXT,title TEXT,score REAL,duration REAL,created REAL,source_name TEXT)")
        digest=hashlib.sha256(clip).hexdigest()
        ident="a"*32
        db.execute("INSERT INTO clips VALUES(?,?,?,?,?,?,?)",(ident,"a.mp4","Título",92,90,time.time()+1,"Streamer"))
        db.commit();db.close()
        q=Queue(home,source);q.scan()
        save_config(home,f"http://127.0.0.1:{server.server_port}","private-pairing-token",True,True)
        outbox=HybridOutbox(home/"queue.sqlite3")
        outbox.enqueue_candidate(ident,digest,{"filename":"a.mp4","title":"Título",
          "score":92,"duration":90,"source_name":"Streamer","media_consent":True},now=1)
        client=HybridClient(f"http://127.0.0.1:{server.server_port}","private-pairing-token")
        try:
            from types import SimpleNamespace
            import unittest.mock
            def fake_ffmpeg(command,**kwargs):
                Path(command[-1]).write_bytes(b"synthetic low-resolution audiovisual proxy")
                return SimpleNamespace(returncode=0)
            with unittest.mock.patch("publisher_local.hybrid_sync_worker.shutil.which",return_value="/synthetic/ffmpeg"), \
                 unittest.mock.patch("publisher_local.hybrid_sync_worker.subprocess.run",side_effect=fake_ffmpeg):
                first=sync_once(q,client,now=2)
            self.assertEqual(first,"HYBRID_UPLOAD_SENT")
            second=sync_once(q,client,now=32)
            self.assertEqual(second,"HYBRID_ANALYSIS_UPDATED")
            self.assertEqual(state["uploads"],1)
            row=q.db.execute("SELECT state,result_json FROM gemini_work WHERE clip_id=?",(ident,)).fetchone()
            self.assertEqual(row["state"],"DONE")
            self.assertIn("evidência observável",row["result_json"])
        finally:
            outbox.close();q.db.close();server.shutdown();server.server_close();thread.join(timeout=2);temp.cleanup()


if __name__=="__main__":unittest.main()
