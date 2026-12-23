import os, tempfile, subprocess, sqlite3, hashlib, json, urllib.request, threading, time, http.server
from pathlib import Path
from unittest.mock import patch
with tempfile.TemporaryDirectory() as tmp:
 root=Path(tmp)/'engine';pub=Path(tmp)/'publisher';gallery=Path(tmp)/'gallery'
 root.mkdir();(root/'clips').mkdir();gallery.mkdir();(root/'vps-receiver-only.enabled').touch()
 os.environ.update(CORTALIVE_DATA=str(root),CORTALIVE_PUBLISHER_HOME=str(pub),CORTALIVE_EXPORT_DIR=str(gallery))
 from core import engine,clip_trash
 from publisher_local import ui_api,vps_delete_client,export_registry
 from publisher_local.queue_local import Queue
 cid='b'*32;jid='c'*32;p=root/'clips'/(cid+'.mp4')
 subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-y','-f','lavfi','-i','color=c=blue:s=160x284:r=12','-f','lavfi','-i','sine=frequency=440','-t','2','-c:v','libx264','-c:a','aac',str(p)],check=True,timeout=20)
 raw=p.read_bytes();sha=hashlib.sha256(raw).hexdigest();size=len(raw)
 with engine.db() as c:
  export_registry.ensure_schema(c)
  if 'delivery_origin' not in {v[1] for v in c.execute('PRAGMA table_info(clips)')}:c.execute("ALTER TABLE clips ADD COLUMN delivery_origin TEXT NOT NULL DEFAULT ''")
  c.execute("INSERT INTO jobs(id,url,platform,state,message,created,updated) VALUES(?,?,?,?,?,?,?)",(jid,'https://kick.com/example','kick','STOPPED','test',time.time(),time.time()))
  c.execute("INSERT INTO clips(id,job_id,filename,title,score,duration,created,source_name,source_platform,capture_accepted,delivery_origin) VALUES(?,?,?,?,?,?,?,?,?,?,?)",(cid,jid,p.name,'Teste lixeira',90,2,time.time(),'example','kick',1,'vps'))
  c.execute("CREATE TABLE IF NOT EXISTS vps_delivery_receipts (id TEXT PRIMARY KEY REFERENCES clips(id),sha256 TEXT NOT NULL,size INTEGER NOT NULL,received REAL NOT NULL)")
  c.execute('INSERT INTO vps_delivery_receipts VALUES(?,?,?,?)',(cid,sha,size,time.time()))
  export=gallery/('test-'+cid[:12]+'.mp4');export.write_bytes(raw);export_registry.register_export(c,cid,export,sha)
 q=Queue();q.db.close()
 server=http.server.ThreadingHTTPServer(('127.0.0.1',0),engine.Handler)
 threading.Thread(target=server.serve_forever,daemon=True).start()
 def call(path,post=False):
  req=urllib.request.Request('http://127.0.0.1:'+str(server.server_port)+path,data=b'{}' if post else None,headers={'Authorization':'Bearer '+engine.KEY,'Content-Type':'application/json'})
  with urllib.request.urlopen(req,timeout=10) as resp:return json.load(resp)
 try:
  with patch.object(vps_delete_client,'confirm_remote',side_effect=AssertionError('não enviar DELETE antes de duas horas')):
   result=call('/api/clips/'+cid+'/delete',True);assert result['trash_expires']>time.time(),result
   assert not p.exists() and not export.exists()
   assert call('/api/clip-trash')['clips'][0]['id']==cid
   with sqlite3.connect(pub/'queue.sqlite3') as c:assert c.execute("SELECT state FROM hybrid_events WHERE action='DELETE' AND clip_id=?",(cid,)).fetchone()==('DONE',)
   result=call('/api/clip-trash/'+cid+'/restore',True);assert result['clip']['id']==cid
   assert p.read_bytes()==raw and not call('/api/clip-trash')['clips']
   with sqlite3.connect(root/'next.sqlite3') as c:
    assert c.execute('SELECT delivery_origin FROM clips WHERE id=?',(cid,)).fetchone()==('vps',)
    assert c.execute('SELECT sha256,size FROM vps_delivery_receipts WHERE id=?',(cid,)).fetchone()==(sha,size)
   result=call('/api/clips/'+cid+'/delete',True);assert not p.exists()
  calls=[];clip_trash.purge(root,lambda *a:calls.append(a),result['trash_expires']+1)
  assert calls==[(cid,sha,size)] and not list((root/'clip-trash').glob('*.mp4'))
  print('HTTP_DELETE_RESTORE_EXPIRE_OK',size,sha[:12],flush=True)
 finally:server.shutdown();server.server_close()
