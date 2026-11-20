"""Exporta clipes prontos do CortaLive para a galeria, preservando os originais."""
from pathlib import Path
import hashlib, os, re, shutil, sqlite3, sys, unicodedata

DATA=Path(os.environ.get("CORTALIVE_DATA",str(Path.home()/".cortalive-termux")))
SOURCE=DATA/"clips"
TARGET=Path(os.environ.get("CORTALIVE_EXPORT_DIR",str(Path.home()/"storage"/"movies"/"CortaLive")))
def safe_title(text):
    ascii_text=unicodedata.normalize("NFKD",text or "").encode("ascii","ignore").decode()
    name=re.sub(r"[^A-Za-z0-9_-]+","-",ascii_text).strip("-")[:65]
    return name or "Clipe"
def sha(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda:f.read(1024*1024),b""):h.update(block)
    return h.digest()
def run():
    try:
        TARGET.mkdir(parents=True,exist_ok=True)
        probe=TARGET/(".cortalive-probe-"+str(os.getpid()))
        probe.write_text("ok")
        probe.unlink()
    except OSError as exc:
        print("STORAGE_PERMISSION_REQUIRED",str(exc),flush=True)
        return 2
    if not SOURCE.is_dir():
        print("EXPORT_READY_NO_CLIPS",flush=True)
        return 0
    titles={}
    db=DATA/"next.sqlite3"
    if db.exists():
        with sqlite3.connect(f"file:{db}?mode=ro",uri=True,timeout=3) as conn:
            titles=dict(conn.execute("SELECT id,title FROM clips"))
    transferred=0
    for clip in sorted(SOURCE.glob("*.mp4")):
        if not re.fullmatch(r"[0-9a-f]{32}",clip.stem):continue
        if clip.stat().st_size<4096:continue
        # Only fully committed, database-registered clips are visible in the gallery.
        if clip.stem not in titles:continue
        name=safe_title(titles.get(clip.stem,"CortaLive"))
        out=TARGET/f"{name}-{clip.stem[:12]}.mp4"
        try:
            if out.exists() and out.stat().st_size==clip.stat().st_size:
                continue
            tmp=TARGET/("."+clip.stem+".partial")
            with clip.open("rb") as src,tmp.open("wb") as dest:
                shutil.copyfileobj(src,dest,1024*1024)
                dest.flush();os.fsync(dest.fileno())
            if tmp.stat().st_size!=clip.stat().st_size or sha(tmp)!=sha(clip):
                raise OSError("copy check failed")
            os.replace(tmp,out)
            transferred+=1
        except Exception as exc:
            print("CLIP_EXPORT_FAILED",clip.name,str(exc),flush=True)
            try:tmp.unlink(missing_ok=True)
            except OSError:pass
    print("EXPORT_OK",transferred,"path="+str(TARGET),flush=True)
    return 0
if __name__=="__main__":sys.exit(run())
