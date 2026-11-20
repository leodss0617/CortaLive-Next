"""Codespaces controls on localhost:8788, without interrupting the recording engine.
All lifecycle actions require the local CortaLive session key and an explicit confirmation.
"""
import hmac
import http.cookies
import http.server
import json
import os
from pathlib import Path
from . import codespaces_control as cs

DATA=Path(os.environ.get("CORTALIVE_DATA",str(Path.home()/".cortalive-termux")))
KEYFILE=DATA/"token.txt"

class Handler(http.server.BaseHTTPRequestHandler):
    def authenticated(self):
        if self.client_address[0] not in ("127.0.0.1","::1"):return False
        if not KEYFILE.is_file():return False
        key=KEYFILE.read_text(encoding="utf-8").strip()
        auth=self.headers.get("Authorization","")
        if hmac.compare_digest(auth,"Bearer "+key):return True
        cookie=http.cookies.SimpleCookie()
        try:cookie.load(self.headers.get("Cookie",""))
        except Exception:return False
        pair=cookie.get("cortalive_session")
        return pair is not None and hmac.compare_digest(pair.value,key)
    def out(self,code,data):
        body=json.dumps(data,ensure_ascii=False).encode("utf-8")
        self.send_response(code);self.send_header("Content-Type","application/json")
        self.send_header("Cache-Control","no-store")
        self.send_header("Content-Length",str(len(body)));self.end_headers();self.wfile.write(body)
    def do_GET(self):
        if self.path=="/health":return self.out(200,{"ok":True,"module":"codespaces-control"})
        if not self.authenticated():return self.out(401,{"error":"Pareie primeiro com o Termux"})
        if self.path=="/api/codespaces/status":
            return self.out(200,cs.state())
        return self.out(404,{"error":"Rota desconhecida"})
    def do_POST(self):
        if not self.authenticated():return self.out(401,{"error":"Pareie primeiro com o Termux"})
        if self.path not in ("/api/codespaces/activate","/api/codespaces/stop"):
            return self.out(404,{"error":"Rota desconhecida"})
        size=int(self.headers.get("Content-Length","0"))
        if size<1 or size>1024:return self.out(400,{"error":"Corpo inválido"})
        try:body=json.loads(self.rfile.read(size))
        except Exception:return self.out(400,{"error":"JSON inválido"})
        if body.get("confirm") is not True:
            return self.out(400,{"error":"Confirme no aplicativo antes de ligar ou desligar Codespaces"})
        try:
            if self.path.endswith("stop"):return self.out(200,cs.stop())
            return self.out(202,cs.activate(create=body.get("create") is True))
        except Exception as ex:return self.out(409,{"error":str(ex)[:250]})
    def log_message(self,fmt,*args):pass

if __name__=="__main__":
    if not cs.enabled():raise SystemExit("Controller requires local Termux opt-in")
    server=http.server.ThreadingHTTPServer(("127.0.0.1",8788),Handler)
    print("CORTALIVE_GITHUB_CONTROL_READY 127.0.0.1:8788",flush=True)
    server.serve_forever()
