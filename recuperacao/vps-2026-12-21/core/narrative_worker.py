"""Independent, read-only DB observer. Results are diagnostic, not editorial decisions."""
from __future__ import annotations
import argparse, hashlib, json, os, re, shutil, sqlite3, subprocess, tempfile, time
from pathlib import Path
from .narrative_observer import observe_speech, supports_visual, observe
ID=re.compile(r'^[a-f0-9]{32}$')

def validated_files(data,jid,manifest):
    if not ID.fullmatch(jid):return []
    root=(data/'sessions'/jid).resolve()
    out=[]
    try:
        for item in manifest.get('files',[]):
            p=Path(item['path'])
            if p.is_symlink() or p.resolve(strict=True)!=p or not p.is_relative_to(root) or p.suffix!='.ts':return []
            st=p.stat()
            if st.st_size!=item['size'] or st.st_mtime_ns!=item['mtime_ns']:return []
            out.append(p)
        if not out or len(out)>60 or len({p.parent for p in out})!=1:return []
    except (OSError,KeyError,TypeError,ValueError):return []
    return out

def visual(data,jid,url,manifest,lines):
    result=observe_speech(lines,float(manifest['duration']))
    result['visual_state']='UNAVAILABLE'
    if shutil.disk_usage(data).free<4*1024**3:return result
    files=validated_files(data,jid,manifest)
    if not files:return result
    try:
        with tempfile.TemporaryDirectory(prefix='narrative-source-',dir=data/'narrative-observations') as temp:
            p=Path(temp); listing=p/'concat.txt'; source=p/'source.mkv'
            listing.write_text(''.join("file '"+str(f).replace("'","'\\''")+"'\n" for f in files))
            r=subprocess.run(['nice','-n','19','ffmpeg','-v','error','-nostdin','-f','concat','-safe','0','-i',str(listing),'-map','0:v:0','-an','-c:v','copy',str(source)],capture_output=True,timeout=60)
            if r.returncode:return result
            return observe(url,source,float(manifest['offset']),float(manifest['duration']),lines)
    except (OSError,ValueError,KeyError,subprocess.TimeoutExpired):return result

def run(data:Path, *, enable_visual=False):
    out=data/'narrative-observations';out.mkdir(mode=0o700,exist_ok=True)
    # mode=ro: no DB changes, no editorial score changes, no delivery or publishing API.
    uri=(data/'next.sqlite3').resolve().as_uri()+'?mode=ro'
    with sqlite3.connect(uri,uri=True,timeout=5) as c:
        rows=c.execute('SELECT c.id,c.job_id,j.url,o.manifest FROM clips c JOIN jobs j ON j.id=c.job_id JOIN clip_originals o ON o.clip_id=c.id WHERE c.capture_accepted=1 ORDER BY c.created DESC LIMIT 100').fetchall()
    count=0; heavy=False
    for cid,jid,url,raw in rows:
        if not ID.fullmatch(cid) or not ID.fullmatch(jid):continue
        try:
            manifest=json.loads(raw);duration=float(manifest['duration'])
            if manifest.get('job_id')!=jid or not 0<duration<=480.1:continue
            digest=hashlib.sha256(raw.encode()).hexdigest()
            dst=out/(cid+'.json')
            old=json.loads(dst.read_text()) if dst.is_file() else {}
            eligible=supports_visual(url)
            if old.get('manifest_sha256')==digest and not (enable_visual and not heavy and old.get('visual_state')=='PENDING'):continue
            lines=manifest.get('variant_speech',[])
            result=observe_speech(lines,duration)
            if eligible:
                if enable_visual and not heavy:
                    heavy=True;result=visual(data,jid,url,manifest,lines)
                else:result['visual_state']='PENDING'
            result.update(clip_id=cid,job_id=jid,manifest_sha256=digest,observed_at=time.time(),source_offset=manifest.get('offset'),observed_duration=duration)
            with tempfile.NamedTemporaryFile(dir=out,mode='w',delete=False,encoding='utf8') as f:
                json.dump(result,f,ensure_ascii=False);name=f.name
            os.replace(name,dst);count+=1
        except (ValueError,TypeError,KeyError,OSError) as exc:
            print('observer_error',cid,type(exc).__name__,flush=True)
    return count

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--data',type=Path,required=True);ap.add_argument('--visual',action='store_true');a=ap.parse_args()
    print('narrative receipts updated:',run(a.data,enable_visual=a.visual),flush=True)
if __name__=='__main__':main()
