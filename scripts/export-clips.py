"""Export registered CortaLive clips to the gallery without claiming user files."""
from pathlib import Path
import hashlib, os, re, shutil, sqlite3, sys, unicodedata

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from publisher_local.export_registry import ensure_schema, is_deleted, register_export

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
    return h.hexdigest()

def run(data=None,target=None):
    DATA=Path(data or os.environ.get("CORTALIVE_DATA",str(Path.home()/".cortalive-termux")))
    SOURCE=DATA/"clips"
    TARGET=Path(target or os.environ.get("CORTALIVE_EXPORT_DIR",str(Path.home()/"storage"/"movies"/"CortaLive")))
    try:
        TARGET.mkdir(parents=True,exist_ok=True)
        probe=TARGET/(".cortalive-probe-"+str(os.getpid()))
        probe.write_text("ok");probe.unlink()
    except OSError as exc:
        print("STORAGE_PERMISSION_REQUIRED",type(exc).__name__,flush=True)
        return 2
    if not SOURCE.is_dir() or not (DATA/"next.sqlite3").is_file():
        print("EXPORT_READY_NO_CLIPS",flush=True);return 0
    transferred=0
    db=DATA/"next.sqlite3"
    with sqlite3.connect(db,timeout=8) as conn:
        conn.row_factory=sqlite3.Row
        ensure_schema(conn)
        titles={row['id']:row['title'] for row in conn.execute("SELECT id,title FROM clips")}
        for ident,title in sorted(titles.items()):
            if not re.fullmatch(r"[0-9a-f]{32}",str(ident)) or is_deleted(conn,ident):continue
            clip=SOURCE/(ident+".mp4")
            if clip.is_symlink() or not clip.is_file() or clip.stat().st_size<4096:continue
            name=safe_title(title)
            out=TARGET/f"{name}-{ident[:12]}.mp4"
            registered=conn.execute("SELECT path,digest FROM cortalive_managed_exports WHERE clip_id=?",(ident,)).fetchone()
            # Renaming a title must not create a second unmanaged gallery copy.
            if registered:
                prior=Path(registered['path'])
                if not prior.is_symlink() and prior.resolve().is_relative_to(TARGET.resolve()) and prior.is_file():
                    continue
            if out.exists():
                if not registered or Path(registered['path'])!=out.resolve():
                    continue
                try:
                    if sha(out)==registered['digest'] and registered['digest']==sha(clip):continue
                except OSError:continue
                # A changed managed copy is preserved for the owner.
                continue
            try:
                before=(clip.stat().st_size,clip.stat().st_mtime_ns)
                expected=sha(clip)
                tmp=TARGET/("."+ident+"."+str(os.getpid())+".partial")
                with clip.open("rb") as src,tmp.open("xb") as dest:
                    shutil.copyfileobj(src,dest,1024*1024);dest.flush();os.fsync(dest.fileno())
                if (clip.stat().st_size,clip.stat().st_mtime_ns)!=before or tmp.stat().st_size!=before[0] or sha(tmp)!=expected:
                    raise OSError("source copy check failed")
                conn.execute("BEGIN IMMEDIATE")
                if is_deleted(conn,ident):
                    conn.rollback();tmp.unlink(missing_ok=True);continue
                if out.exists():raise FileExistsError("gallery destination already exists")
                os.replace(tmp,out)
                register_export(conn,ident,out,expected)
                transferred+=1
            except Exception as exc:
                if conn.in_transaction:conn.rollback()
                print("CLIP_EXPORT_FAILED",type(exc).__name__,flush=True)
                try:tmp.unlink(missing_ok=True)
                except (OSError,UnboundLocalError):pass
    print("EXPORT_OK",transferred,"path="+str(TARGET),flush=True)
    return 0

if __name__=="__main__":sys.exit(run())
