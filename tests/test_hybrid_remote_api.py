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
                        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health",timeout=1):break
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
                    status=client.candidate_status("a"*32)
                    self.assertEqual(status["digest"],source_digest)
                    request=urllib.request.Request(f"http://127.0.0.1:{port}/api/status",
                        headers={"Authorization":"Bearer "+token})
                    with urllib.request.urlopen(request,timeout=3) as response:dashboard=json.loads(response.read())
                    self.assertNotIn("a"*32,{clip["id"] for clip in dashboard["clips"]})
                    client.delete_candidate("a"*32)
                    self.assertEqual(client.candidate_status("a"*32)["state"],"DELETED")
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
