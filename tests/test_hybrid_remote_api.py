import hashlib
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

from publisher_local.hybrid_client import HybridClient


ROOT=Path(__file__).resolve().parents[1]


class HybridRemoteApiTests(unittest.TestCase):
    def test_authenticated_candidate_upload_hides_independent_vps_and_tombstone_blocks_resurrection(self):
        with tempfile.TemporaryDirectory(prefix="cortalive-hybrid-api-") as temp:
            data=Path(temp)/"data";publisher=Path(temp)/"publisher"
            env=dict(os.environ,CORTALIVE_DATA=str(data),CORTALIVE_PUBLISHER_HOME=str(publisher),
                     PYTHONDONTWRITEBYTECODE="1")
            with socket.socket() as sock:
                sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
            proc=subprocess.Popen([sys.executable,"-m","core.engine","--host","127.0.0.1","--port",str(port)],
                cwd=ROOT,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            try:
                deadline=time.monotonic()+20
                while time.monotonic()<deadline and proc.poll() is None:
                    try:
                        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health",timeout=1) as response:
                            health=json.loads(response.read())
                            self.assertEqual(health["hybrid_protocol"],1)
                            self.assertTrue(health["hybrid_config"])
                            self.assertEqual(health["revision"],(ROOT/"core/runtime_revision.txt").read_text().strip())
                            break
                    except Exception:time.sleep(.1)
                else:self.fail("isolated engine did not become healthy")
                token=(data/"token.txt").read_text(encoding="utf-8").strip()
                client=HybridClient(f"http://127.0.0.1:{port}",token)
                media=b"synthetic-test-proxy"
                source_digest=hashlib.sha256(b"source-clip").hexdigest()
                with tempfile.TemporaryDirectory() as media_dir:
                    path=Path(media_dir)/"proxy.mp4";path.write_bytes(media)
                    result=client.upload_candidate("a"*32,source_digest,1,path,
                        {"media_consent":True,"title":"Trecho sintético","score":92,
                         "duration":90,"source_name":"Teste"})
                    self.assertEqual(result["state"],"QUEUED")
                    self.assertEqual(result["digest"],source_digest)
                    self.assertEqual(result["revision"],1)
                    status=client.candidate_status("a"*32)
                    self.assertEqual(status["digest"],source_digest)
                    request=urllib.request.Request(f"http://127.0.0.1:{port}/api/status",
                        headers={"Authorization":"Bearer "+token})
                    with urllib.request.urlopen(request,timeout=3) as response:dashboard=json.loads(response.read())
                    self.assertNotIn("a"*32,{clip["id"] for clip in dashboard["clips"]})
                    from publisher_local.queue_local import Queue
                    from publisher_local.gemini_worker import VERSION,init as init_gemini
                    q=Queue(publisher,data)
                    try:
                        init_gemini(q)
                        item=q.db.execute("SELECT digest FROM clips WHERE id=?",("a"*32,)).fetchone()
                        q.db.execute("INSERT INTO gemini_work(clip_id,digest,version,state,attempts,updated,error_code) VALUES(?,?,?,'FAILED',3,1,'QUOTA')",
                                     ("a"*32,item["digest"],VERSION));q.db.commit()
                    finally:q.db.close()
                    retried=client.retry_candidate("a"*32,source_digest,1)
                    self.assertEqual(retried["state"],"PENDING")
                    q=Queue(publisher,data)
                    try:self.assertEqual(q.db.execute("SELECT state FROM gemini_work WHERE clip_id=?",("a"*32,)).fetchone()["state"],"PENDING")
                    finally:q.db.close()
                    from publisher_local.hybrid_remote import HybridRemoteStore
                    store=HybridRemoteStore(data)
                    try:store.tombstone("a"*32)
                    finally:store.close()
                    # Simulate an interrupted cleanup after the tombstone.
                    self.assertTrue(list((data/"clips").glob("hybrid-"+"a"*32+"-*.mp4")))
                    client.delete_candidate("a"*32)
                    self.assertFalse(list((data/"clips").glob("hybrid-"+"a"*32+"-*.mp4")))
                    self.assertEqual(client.candidate_status("a"*32)["state"],"DELETED")
                    self.assertEqual(client.delete_candidate("a"*32)["state"],"DELETED")
                    self.assertEqual(client.delete_candidate("b"*32)["state"],"DELETED")
                    self.assertEqual(client.candidate_status("b"*32)["state"],"DELETED")
                    with self.assertRaises(Exception):
                        client.upload_candidate("a"*32,source_digest,2,path,
                            {"media_consent":True,"title":"Trecho sintético","score":92,
                             "duration":90,"source_name":"Teste"})
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=3)


if __name__=="__main__":unittest.main()
