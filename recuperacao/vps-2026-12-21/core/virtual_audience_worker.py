"""Read-only clip observation. Separate receipts, one new clip per invocation."""
import argparse,contextlib,hashlib,json,os,re,sqlite3,stat,subprocess,tempfile,time,math
from pathlib import Path
from .virtual_audience import VERSION,evaluate,validate_report,apply_framing
ID=re.compile('[a-f0-9]{32}')
def frame(file,t):
    r=subprocess.run(['ffmpeg','-v','error','-nostdin','-ss',str(t),'-threads','1','-i',str(file),'-an','-frames:v','1','-vf','scale=64:112:force_original_aspect_ratio=decrease,pad=64:112:(ow-iw)/2:(oh-ih)/2','-pix_fmt','gray','-f','rawvideo','-threads','1','-'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=12)
    if r.returncode!=0 or len(r.stdout)!=64*112:return None
    return r.stdout
def frames(file,d):
    span=min(30.,max(10.,d/12)); pts={round(d*.1,2),round(min(.2,d*.1),2),round(min(1.4,d*.45),2),round(min(2.8,d*.88),2)}
    a=0.
    while a<d:
        pts.add(round(a+(min(a+span,d)-a)*.5,2));a+=span
    previous=None; result=[]
    for t in sorted(x for x in pts if 0<=x<d):
        try:p=frame(file,t)
        except (OSError,subprocess.SubprocessError):continue
        if p is None:continue
        n=len(p);mean=sum(p)/n; std=math.sqrt(sum((x-mean)**2 for x in p)/n)
        change=sum(abs(x-y) for x,y in zip(p,previous))/n/255 if previous else 0.
        result.append((t,mean/255,std/255,change));previous=p
    return result
def atomic(dst,r):
    with tempfile.NamedTemporaryFile(mode='w',dir=dst.parent,delete=False,encoding='utf-8') as f:
        json.dump(r,f,ensure_ascii=False,separators=(',',':'));name=f.name
    os.replace(name,dst)
def read(path):
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size>32000:return {}
        r=json.loads(path.read_text(encoding='utf-8'))
        return r if isinstance(r,dict) else {}
    except (OSError,ValueError,TypeError):return {}
def run(root,limit=1,output=None):
    root=root.resolve();dst=output if output is not None else root/'virtual-audience';dst.mkdir(mode=0o700,exist_ok=True)
    with contextlib.closing(sqlite3.connect((root/'next.sqlite3').as_uri()+'?mode=ro',uri=True,timeout=5)) as c:
        rows=c.execute('SELECT c.id,c.filename,c.duration,o.manifest FROM clips c LEFT JOIN clip_originals o ON o.clip_id=c.id ORDER BY c.created DESC LIMIT 100').fetchall()
    audit=read(Path('/var/lib/cortalive-watch/framing-agents-health.json'))
    audits={r['id']:r for r in audit.get('recent',[]) if isinstance(r,dict) and 'id' in r}
    done=0
    for ident,name,d,raw in rows:
        if not isinstance(ident,str) or not ID.fullmatch(ident) or name!=ident+'.mp4' or not 0<float(d)<=480.5:continue
        p=root/'clips'/name
        if p.is_symlink() or not p.is_file():continue
        try:
            before=p.stat(); source=hashlib.sha256((raw or '').encode()).hexdigest()
            qa=audits.get(ident,{})
            stamp=[before.st_size,before.st_mtime_ns,source,qa.get('sha256'),qa.get('final_narrow')]
            old=read(dst/(ident+'.json'))
            if old.get('version')==VERSION and old.get('stamp')==stamp:continue
            manifest=json.loads(raw or '{}')
            # Raw variant_speech is time-aligned to this exported clip.
            rowspeech=manifest.get('variant_speech',[])
            if not isinstance(rowspeech,list):rowspeech=[]
            d=float(d); visual=frames(p,d) if rowspeech else []
            with p.open('rb') as f:sha=hashlib.file_digest(f,'sha256').hexdigest()
            after=p.stat()
            if (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns):continue
            result=evaluate(d,rowspeech,visual)
            result.update(clip_id=ident,sha256=sha,duration=d,stamp=stamp,observed_at=time.time())
            apply_framing(result,qa)
            if not validate_report(result,ident,sha,d):continue
            atomic(dst/(ident+'.json'),result);done+=1
            print('AUDIENCE',ident,result['state'],result['score'],result['hook_score'],result['evidence'],flush=True)
            if done>=limit:break
        except (ValueError,TypeError,KeyError,OSError) as e:print('AUDIENCE_RETRY',ident,type(e).__name__,flush=True)
    return done
def main():
    p=argparse.ArgumentParser();p.add_argument('--data',required=True,type=Path);p.add_argument('--limit',type=int,default=1);a=p.parse_args()
    print('audience receipts:',run(a.data,max(1,min(3,a.limit))),flush=True)
if __name__=='__main__': main()
