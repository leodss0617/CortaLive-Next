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
                self.deleted.append(clip_id);return {"state":"DELETED","clip_id":clip_id}
        client=DeleteClient()
        try:
            result=sync_once(q,client,now=2)
            self.assertEqual(result,"HYBRID_DELETE_SYNCED")
            self.assertEqual(client.deleted,[ident])
            self.assertEqual(outbox.pending(now=3),[])
        finally:
            outbox.close();q.db.close();temp.cleanup()

    def test_pending_remote_analysis_does_not_starve_local_deletion(self):
        temp=tempfile.TemporaryDirectory()
        root=Path(temp.name);home=root/"queue";source=root/"source"
        source.mkdir();q=Queue(home,source);outbox=HybridOutbox(home/"queue.sqlite3")
        clip="c"*32;analysis=outbox.enqueue_analysis(clip,"d"*64,1,{},now=1)
        outbox.mark_attempt(analysis,now=1);outbox.mark_sent(analysis,now=1,poll_after=5)
        deletion=outbox.tombstone("e"*32,now=1)
        class FairClient:
            def __init__(self):self.deleted=[]
            def candidate_status(self,ident):return {"clip_id":ident,"digest":"d"*64,"revision":1,"state":"QUEUED"}
            def delete_candidate(self,ident):self.deleted.append(ident);return {"state":"DELETED","clip_id":ident}
        client=FairClient();save_config(home,"https://vps.example.com","private-pairing-token",True,True)
        try:
            result=sync_once(q,client,now=10)
            self.assertEqual(result,"HYBRID_DELETE_SYNCED")
            self.assertEqual(client.deleted,["e"*32])
            self.assertEqual(outbox.db.execute("SELECT polls,attempts FROM hybrid_events WHERE event_id=?",(analysis,)).fetchone()[:],(1,1))
            self.assertEqual(outbox.db.execute("SELECT state FROM hybrid_events WHERE event_id=?",(deletion,)).fetchone()[0],"DONE")
        finally:outbox.close();q.db.close();temp.cleanup()

    def test_local_engine_busy_defers_without_spending_retry(self):
        from unittest.mock import patch
        from publisher_local.queue_local import digest
        temp=tempfile.TemporaryDirectory();root=Path(temp.name);home=root/"queue";source=root/"source"
        (source/"clips").mkdir(parents=True);media=source/"clips"/"one.mp4";media.write_bytes(b"synthetic")
        q=Queue(home,source);sha=digest(media);ident="f"*32
        q.db.execute("INSERT INTO clips(id,filename,digest,score,duration,caption,created,source_name) VALUES(?,?,?,?,?,?,?,?)",(ident,media.name,sha,90,90,"caption",1,"Streamer"));q.db.commit()
        outbox=HybridOutbox(home/"queue.sqlite3");event=outbox.enqueue_candidate(ident,sha,{"filename":media.name,"media_consent":True},now=1)
        save_config(home,"https://vps.example.com","private-pairing-token",True,True)
        try:
            with patch("publisher_local.hybrid_sync_worker._proxy",side_effect=BlockingIOError):
                self.assertEqual(sync_once(q,now=2),"HYBRID_WAIT_LOCAL_BUSY")
            row=outbox.db.execute("SELECT attempts,state FROM hybrid_events WHERE event_id=?",(event,)).fetchone()
            self.assertEqual((row['attempts'],row['state']),(0,'RETRY'))
        finally:outbox.close();q.db.close();temp.cleanup()

    def test_completed_remote_title_updates_only_matching_generic_source_clip(self):
        from publisher_local.hybrid_sync_worker import _persist_gallery_title
        from publisher_local.queue_local import digest
        temp=tempfile.TemporaryDirectory();root=Path(temp.name);source=root/"source";home=root/"queue"
        (source/"clips").mkdir(parents=True);media=source/"clips"/"one.mp4";media.write_bytes(b"synthetic final clip")
        with sqlite3.connect(source/"next.sqlite3") as db:
            db.execute("CREATE TABLE clips(id TEXT PRIMARY KEY,filename TEXT,title TEXT,source_name TEXT)")
            db.execute("INSERT INTO clips VALUES(?,?,?,?)",("a"*32,media.name,"Momento marcado por você","Streamer"))
        q=Queue(home,source);row={"id":"a"*32,"filename":media.name,"digest":digest(media),"score":95,"duration":90,"source_name":"Streamer"}
        analysis={"quality_score":90,"start_seconds":1,"end_seconds":89,"cut_incomplete":False,
          "titles":["Resgate inesperado na ponte","Alternativa factual","Terceiro título curto"],"best_title_index":0,
          "caption":"O streamer encontra um resgate na ponte.","hashtags":["#Games","#Live","#Clipes","#Resgate","#Momento"],
          "evidence":[{"start_seconds":1,"end_seconds":2,"text":"início do resgate","confidence":0.95},{"start_seconds":88,"end_seconds":89,"text":"fim do resgate","confidence":0.95}]}
        try:
            self.assertTrue(_persist_gallery_title(q,row,analysis))
            with sqlite3.connect(source/"next.sqlite3") as db:self.assertEqual(db.execute("SELECT title FROM clips WHERE id=?",(row['id'],)).fetchone()[0],analysis['titles'][0])
            with sqlite3.connect(source/"next.sqlite3") as db:db.execute("UPDATE clips SET title='Streamer · Momento marcado' WHERE id=?",(row['id'],))
            self.assertTrue(_persist_gallery_title(q,row,analysis))
            with sqlite3.connect(source/"next.sqlite3") as db:db.execute("UPDATE clips SET title='Meu título manual' WHERE id=?",(row['id'],))
            self.assertFalse(_persist_gallery_title(q,row,analysis))
        finally:q.db.close();temp.cleanup()

    def test_result_after_seven_remote_polls_updates_same_clip_and_publisher_review(self):
        from unittest.mock import patch
        from publisher_local.queue_local import digest
        from publisher_local.hybrid_sync_worker import sync_once
        temp=tempfile.TemporaryDirectory();root=Path(temp.name);home=root/"queue";source=root/"source"
        (source/"clips").mkdir(parents=True);media=source/"clips"/"clip.mp4";media.write_bytes(b"synthetic final clip")
        ident="9"*32;sha=digest(media)
        with sqlite3.connect(source/"next.sqlite3") as db:
            db.execute("CREATE TABLE clips(id TEXT,filename TEXT,title TEXT,score REAL,duration REAL,created REAL,source_name TEXT,source_platform TEXT,source_stream_id TEXT,source_channel_id TEXT,sequence_connection TEXT,sequence_start REAL,transcript TEXT)")
            db.execute("INSERT INTO clips VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",(ident,media.name,"Momento marcado por você",92,90,time.time()+1,"Streamer","kick","","","conn",0,""))
        q=Queue(home,source);q.scan();outbox=HybridOutbox(home/"queue.sqlite3")
        event=outbox.enqueue_candidate(ident,sha,{"filename":media.name,"title":"Momento marcado por você","source_name":"Streamer","source_platform":"kick","score":92,"duration":90,"media_consent":True},now=1)
        outbox.mark_attempt(event,now=1);outbox.mark_sent(event,now=1,poll_after=5)
        result={"quality_score":90,"start_seconds":1,"end_seconds":89,"cut_incomplete":False,
          "titles":["Reação surpreendente no final","Alternativa contextual","Terceira opção curta"],"best_title_index":0,
          "caption":"O streamer reage ao lance no final da partida.","hashtags":["#Games","#Live","#Clipes","#Reação","#Momento"],
          "evidence":[{"start_seconds":1,"end_seconds":3,"text":"o lance começa","confidence":0.95},{"start_seconds":87,"end_seconds":89,"text":"reação no final","confidence":0.96}]}
        class DelayedClient:
            polls=0
            def candidate_status(self,clip_id):
                self.polls+=1
                state="QUEUED" if self.polls<=6 else "DONE"
                return {"clip_id":clip_id,"digest":sha,"revision":1,"state":state,"analysis":result if state=="DONE" else None}
        client=DelayedClient();save_config(home,"https://vps.example.com","private-pairing-token",True,True)
        try:
            for now in (31,62,93,124,155,186):
                sync_once(q,client,now=now)
            self.assertEqual(sync_once(q,client,now=217),"HYBRID_ANALYSIS_UPDATED")
            counts=outbox.db.execute("SELECT attempts,failure_attempts,polls,state FROM hybrid_events WHERE event_id=?",(event,)).fetchone()
            self.assertEqual(tuple(counts),(1,0,7,"DONE"))
            saved=q.db.execute("SELECT state,result_json FROM gemini_work WHERE clip_id=?",(ident,)).fetchone()
            self.assertEqual(saved['state'],'DONE');self.assertIn(result['titles'][0],saved['result_json'])
            with sqlite3.connect(source/"next.sqlite3") as db:self.assertEqual(db.execute("SELECT title FROM clips WHERE id=?",(ident,)).fetchone()[0],result['titles'][0])
            from publisher_local import ui_api
            with patch.object(ui_api,'HOME',home),patch.object(ui_api,'SOURCE',source),patch.object(ui_api,'Queue',side_effect=lambda:Queue(home,source)):
                row=ui_api.listing()['clips'][0]
                self.assertTrue(row['gemini_ready']);self.assertTrue(row['caption'].startswith(result['titles'][0]))
                self.assertEqual(row['state'],'REVIEW')
        finally:outbox.close();q.db.close();temp.cleanup()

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
