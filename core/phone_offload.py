"""CortaLive Windows -> Android offload. No deletion without HMAC receipt."""
import hashlib,hmac,http.client,json,os,pathlib,sqlite3,socket,time,sys,re
from urllib.parse import quote,urlsplit

ROOT=pathlib.Path(__file__).resolve().parents[1]
DATA=ROOT/"data"
CONFIG=ROOT/"phone_sync.json"
ACTIVE={"QUEUED","CONNECTING","CAPTURING","ANALYZING","RENDERING"}
def sha(path):
 h=hashlib.sha256()
 with path.open("rb") as f:
  for b in iter(lambda:f.read(1048576),b""):h.update(b)
 return h.hexdigest()
def hmac_hex(key,text):return hmac.new(key,text.encode(),hashlib.sha256).hexdigest()
def safe_pc(name):return re.sub("[^A-Za-z0-9_-]","-",name)[:80]
def eligible_files():
 cutoff=time.time()-45
 try:
  con=sqlite3.connect(f"file:{(DATA/'next.sqlite3').as_posix()}?mode=ro",uri=True)
  active={x[0] for x in con.execute('SELECT id FROM jobs WHERE state IN ("QUEUED","CONNECTING","CAPTURING","ANALYZING","RENDERING")')}
  con.close()
 except sqlite3.Error:
  active={"*"}
 for src,category in (("clips","Clipes"),("sessions","Capturas"),("reports","Relatorios")):
  base=DATA/src
  if not base.is_dir():continue
  for path in base.rglob("*"):
   if not path.is_file() or path.is_symlink() or path.stat().st_mtime>cutoff:continue
   rel=path.relative_to(base)
   if src=="sessions" and ("*" in active or rel.parts[0] in active):continue
   if path.suffix.lower() not in (".mp4",".mkv",".ts",".aac",".webm",".log",".json",".txt",".png",".jpg",".pdf",".csv"):continue
   yield path,category+"/"+"/".join(rel.parts)
 for path in DATA.glob("*"):
  if path.is_file() and path.name not in ("next.sqlite3","token.txt") and path.suffix.lower() in (".jpg",".png",".txt",".log",".pdf",".csv") and path.stat().st_mtime<=cutoff:
   yield path,"Outros/"+path.name
def backup_db():
 src=DATA/"next.sqlite3"
 if not src.exists():return None
 temp=DATA/".phone_sync"/"next.sqlite3"
 temp.parent.mkdir(parents=True,exist_ok=True)
 temp.unlink(missing_ok=True)
 with sqlite3.connect(src) as db,sqlite3.connect(temp) as backup:
  db.backup(backup)
 return temp
def upload(src,rel,config):
 url=urlsplit(config["url"].rstrip("/"));key=pathlib.Path(config["key_file"]).read_text().strip().encode()
 if url.scheme not in ("http","https") or not url.hostname:raise RuntimeError("INVALID_URL")
 if len(key)<24:raise RuntimeError("INVALID_KEY")
 device=safe_pc(socket.gethostname())
 name="/".join(quote(x,safe="-._~") for x in ("PCs/"+device+"/"+rel).split("/"))
 size=src.stat().st_size;stamp=src.stat().st_mtime_ns;digest=sha(src);moment=str(int(time.time()))
 msg=f"PUT\n{name}\n{moment}\n{size}\n{digest}"
 sign=hmac_hex(key,msg)
 c=(http.client.HTTPSConnection if url.scheme=="https" else http.client.HTTPConnection)(url.hostname,url.port,timeout=180)
 try:
  c.putrequest("PUT","/upload/"+name)
  for k,v in {"Content-Length":str(size),"X-CortaLive-Timestamp":moment,"X-CortaLive-SHA256":digest,"X-CortaLive-Signature":sign}.items():c.putheader(k,v)
  c.endheaders()
  with src.open("rb") as handle:
   for part in iter(lambda:handle.read(1048576),b""):c.send(part)
  res=c.getresponse();receipt=res.getheader("X-CortaLive-Receipt","")
  answer=json.loads(res.read(16384))
  expect=hmac_hex(key,f"CONFIRMED\n{name}\n{size}\n{digest}")
  if res.status not in (200,201) or answer.get("sha256")!=digest or answer.get("bytes")!=size or not hmac.compare_digest(receipt,expect):
   raise RuntimeError("NO_VERIFIED_RECEIPT_"+str(res.status))
  current=src.stat()
  if current.st_size!=size or current.st_mtime_ns!=stamp:raise RuntimeError("FILE_CHANGED")
  return True
 finally:c.close()
def run_once():
 if not CONFIG.exists():return "WAITING_FOR_PHONE_CONFIG"
 cfg=json.loads(CONFIG.read_text(encoding="utf-8-sig"))
 if not cfg.get("url") or not cfg.get("key_file"):return "WAITING_FOR_PHONE_CONFIG"
 sent=deleted=0;errors=[]
 snap=None
 try:
  snap=backup_db()
  if snap:upload(snap,"Dados/next.sqlite3",cfg);sent+=1
 except Exception as e:errors.append(["DB",str(e)])
 finally:
  if snap:snap.unlink(missing_ok=True)
 for src,rel in eligible_files():
  try:
   upload(src,rel,cfg);sent+=1
   if cfg.get("delete_after_verify") is True:
    src.unlink();deleted+=1
  except Exception as e:errors.append([rel,str(e)])
 return {"sent":sent,"deleted":deleted,"errors":errors[:20]}
def main():
 while True:
  try:
   result=run_once()
   if result!="WAITING_FOR_PHONE_CONFIG":
    with (ROOT/'phone_sync.log').open('a',encoding='utf-8') as log:
     log.write(str(result)+'\n')
    if sys.stdout:print(result,flush=True)
  except Exception as ex:
   with (ROOT/'phone_sync.log').open('a',encoding='utf-8') as log:
    log.write('SYNC_RETRY '+str(ex)[:250]+'\n')
   if sys.stdout:print('SYNC_RETRY',str(ex)[:250],flush=True)
  if "--once" in sys.argv:break
  time.sleep(60)
if __name__=="__main__":main()
