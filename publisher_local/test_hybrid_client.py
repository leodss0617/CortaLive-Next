import hashlib
import http.server
import json
import tempfile
import threading
import unittest
from pathlib import Path

from publisher_local.hybrid_client import HybridClient


class HybridClientTests(unittest.TestCase):
    def test_rejects_non_https_remote_and_credentials_in_endpoint(self):
        with self.assertRaises(ValueError):
            HybridClient("http://example.com", "pairing")
        with self.assertRaises(ValueError):
            HybridClient("https://user:pass@example.com", "pairing")

    def test_disabling_analysis_keeps_private_credentials_for_deletion_sync(self):
        from publisher_local.hybrid_client import load_config,save_config
        with tempfile.TemporaryDirectory() as tmp:
            save_config(tmp,"https://vps.example.com","private-pairing-token",True,True)
            save_config(tmp,"https://vps.example.com","private-pairing-token",False,False)
            config=load_config(tmp)
            self.assertFalse(config["enabled"])
            self.assertFalse(config["media_consent"])
            self.assertEqual(config["endpoint"],"https://vps.example.com")
            self.assertEqual(config["token"],"private-pairing-token")

    def test_upload_and_poll_use_authenticated_versioned_contract(self):
        seen = {"parts": {}, "total": 0}
        class Server(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                seen["auth"] = self.headers.get("Authorization")
                seen["protocol"] = self.headers.get("X-CortaLive-Hybrid-Protocol")
                seen["consent"] = self.headers.get("X-CortaLive-Media-Consent")
                data=self.rfile.read(int(self.headers["Content-Length"]))
                if "/parts/" in self.path:
                    index=int(self.path.rsplit("/",1)[1]);seen["parts"][str(index)]=data
                else:
                    seen["path"] = self.path
                    seen["metadata"] = json.loads(__import__("base64").urlsafe_b64decode(
                        self.headers.get("X-CortaLive-Metadata") + "==").decode())
                    seen["media"] = b"".join(seen["parts"][key] for key in sorted(seen["parts"]))
                    seen["total"] = int(self.headers["X-CortaLive-Total-Size"])
                body=json.dumps({"clip_id":"a"*32,"digest":"b"*64,"revision":1,"state":"QUEUED"}).encode()
                self.send_response(202);self.send_header("Content-Length",str(len(body)));self.end_headers();self.wfile.write(body)
            def do_GET(self):
                if "/upload" in self.path:
                    payload=json.dumps({"complete":False,"parts":{str(i):{"sha256":hashlib.sha256(part).hexdigest(),"size":len(part)} for i,part in enumerate(seen["parts"].values())}}).encode()
                else:
                    payload=json.dumps({"clip_id":"a"*32,"digest":"b"*64,"revision":1,
                                        "state":"DONE","analysis":{"summary":"evidência observável"}}).encode()
                self.send_response(200);self.send_header("Content-Length",str(len(payload)));self.end_headers();self.wfile.write(payload)
            def log_message(self,*args): pass
        server=http.server.ThreadingHTTPServer(("127.0.0.1",0),Server)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                media=Path(tmp)/"proxy.mp4";media.write_bytes(b"synthetic")
                digest=hashlib.sha256(b"synthetic").hexdigest()
                client=HybridClient(f"http://127.0.0.1:{server.server_port}","private-pairing-token")
                client.upload_candidate("a"*32,digest,1,media,{"media_consent":True,"title":"Trecho",
                    "source_job_id":"job-123","sequence_start":12.5,
                    "sequence_connection":"capture-1"})
                result=client.candidate_status("a"*32)
            self.assertEqual(seen["auth"],"Bearer private-pairing-token")
            self.assertEqual(seen["protocol"],"1")
            self.assertEqual(seen["consent"],"yes")
            self.assertEqual(seen["media"],b"synthetic")
            self.assertEqual(seen["total"],len(b"synthetic"))
            self.assertEqual(seen["metadata"]["source_job_id"],"job-123")
            self.assertEqual(seen["metadata"]["sequence_start"],12.5)
            self.assertEqual(seen["metadata"]["sequence_connection"],"capture-1")
            self.assertEqual(result["analysis"]["summary"],"evidência observável")
        finally:
            server.shutdown();server.server_close();thread.join(timeout=2)


if __name__=="__main__":unittest.main()
