"""VPS opt-in: retire only whole TS files proven inside a durable saved clip."""
from contextlib import closing
from pathlib import Path
import json,math,os,stat,tempfile,time

def enabled(data,created=None):
    try:
        marker=data/'vps-retire-after-save.enabled'
        if not marker.is_file() or marker.is_symlink():return False
        floor=float((data/'vps-inbox-since').read_text().strip())
        return math.isfinite(floor) and (created is None or created>=floor)
    except (OSError,ValueError,TypeError):return False

def _receipts(r,folder):
    prior=r._read_json(folder/'retired-raw-v1.json')
    if prior is None:return {'version':1,'raw':{},'movies':{}}
    if not isinstance(prior,dict) or prior.get('version')!=1 or not isinstance(prior.get('raw'),dict) or not isinstance(prior.get('movies'),dict):
        raise ValueError('invalid raw retirement receipts')
    return prior

def _save(r,folder,prior):
    path=folder/'retired-raw-v1.json'
    payload=json.dumps(prior,separators=(',',':'),allow_nan=False).encode()
    if len(payload)>r.MAX_LEDGER:raise ValueError('retirement receipt limit')
    fd,temp=tempfile.mkstemp(prefix='.raw-retire-',dir=folder)
    try:
        with os.fdopen(fd,'wb') as f:
            f.write(payload);f.flush();os.fsync(f.fileno())
        os.replace(temp,path)
        fd=os.open(folder,r.DIR)
        try:os.fsync(fd)
        finally:os.close(fd)
    finally:Path(temp).unlink(missing_ok=True)

def _movie(r,base,name,old):
    d=os.open(base,r.DIR)
    try:
        fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=d)
        try:
            q=os.fstat(fd); identity=[q.st_ino,q.st_size,q.st_mtime_ns]
            if not stat.S_ISREG(q.st_mode) or q.st_size<1024 or os.read(fd,12)[4:8]!=b'ftyp':raise ValueError('output is not a stored MP4')
            if old!=identity:os.fsync(fd);os.fsync(d)
            return identity
        finally:os.close(fd)
    finally:os.close(d)

def _review_hold(manifest,now):
    hold=manifest.get('framing_review_hold_until')
    return type(hold) in (int,float) and math.isfinite(hold) and now<hold<=now+7201

def _review_pins(r,db,jid,folder,now):
    pins=set()
    for row in r._bounded_rows(db,"SELECT o.manifest FROM clips c JOIN clip_originals o ON o.clip_id=c.id WHERE c.job_id=?",(jid,)):
        try:
            m=json.loads(row['manifest'])
            if m.get('job_id')!=jid or not _review_hold(m,now):continue
            files=m['files']
            if not 1<=len(files)<=10000:continue
            for raw in files:pins.add(r._raw(raw['path'],folder))
        except (OSError,KeyError,ValueError,TypeError):continue
    return pins

def _coverage(r,db,data,jid,folder,positions,prior,delivered=frozenset()):
    rows=r._bounded_rows(db,"""SELECT c.id,c.filename,c.duration,o.manifest
        FROM clips c JOIN clip_originals o ON o.clip_id=c.id
        WHERE c.job_id=? AND c.capture_accepted=1 AND coalesce(c.source_platform,'') NOT IN ('','hybrid')""",(jid,))
    saved=set();windows=[];sources={};movies={}
    for row in rows:
        try:
            i=row['id']
            if not isinstance(i,str) or not r.ID.fullmatch(i) or row['filename']!=i+'.mp4':continue
            m=json.loads(row['manifest'])
            # New clip only: give unresolved framing a bounded window for
            # re-editing before the existing early-retirement routine.
            if _review_hold(m,time.time()):continue
            single=m.get('single_story') is True
            if single and i not in delivered:continue
            if m['job_id']!=jid or not 1<=len(m['files'])<=(10000 if single else 300):continue
            off=r._number(m['offset']);seconds=min(r._number(m['duration']),r._number(row['duration']))
            if seconds<2 or (not single and seconds>600):continue
            first=None;last=None;exact={}
            for raw in m['files']:
                path=r._raw(raw['path'],folder);a,b,n=positions[path]
                key=str(path.relative_to(folder)); identity=[raw['size'],raw['mtime_ns']]
                if not all(type(x) is int and x>0 for x in identity):raise ValueError('invalid identity')
                try:
                    q=path.lstat()
                    if not stat.S_ISREG(q.st_mode) or q.st_nlink!=1 or [q.st_size,q.st_mtime_ns]!=identity:
                        raise ValueError('raw identity changed')
                    exact[path]=(key,identity,q.st_ino)
                except FileNotFoundError:
                    # Persist exact intents before unlinking so capped/crashed
                    # passes can continue without trusting arbitrary absences.
                    if prior['raw'].get(key)!=identity:raise
                if last is not None and (n!=last[1]+1 or path.parent!=last[2] or abs(a-last[0])>1e-7):
                    raise ValueError('non-contiguous capture')
                if first is None:first=a
                last=(b,n,path.parent)
            if first+off+seconds>last[0]+1e-7:continue
            # Primary acceptance is written only after the engine probes and
            # quality-checks the final. This verifies identity and durability.
            movies[i]=_movie(r,data/'clips',row['filename'],prior['movies'].get(i))
            windows.append((first+off,first+off+seconds));saved.add(i);sources.update(exact)
        except (OSError,KeyError,ValueError,TypeError):continue
    return windows,saved,sources,movies

def apply(r,db,data,jid,folder,positions,timeline,spans,total,finished,marker,active_edit,now,*,manual_edge=None,dry_run=False):
    # Called under the live capture, render and DB admission guards.
    if folder.resolve()!=data.resolve()/'sessions'/jid:return (0,0)
    prior=_receipts(r,folder)
    from .story_cursor import retirement_edge,delivered_set
    delivered=delivered_set(db)
    windows,saved,sources,movies=_coverage(r,db,data,jid,folder,positions,prior,delivered)
    if not windows:return (0,0)
    # Do not touch the TS currently being written or the two newest completed
    # files. Preserve the segment containing the resume anchor itself.
    edge=total if finished else (spans[-3][0] if len(spans)>2 else 0.)
    if manual_edge is not None:edge=min(edge,manual_edge)
    edge=retirement_edge(folder,edge,delivered)
    if marker is not None:
        if not isinstance(marker,dict):return (0,0)
        edge=min(edge,max(0.,r._number(marker['end'])-.1))
    covered=r._retirable_ranges([(0.,edge)],windows)
    if not covered:return (0,0)
    pins=r._protected(db,data,jid,folder,timeline,now,active_edit,saved=saved)
    shortlist=[]
    for end,path in spans:
        if end>edge or len(shortlist)>=r.MAX_FILES:break
        if path in pins or path not in sources:continue
        if any(a<=positions[path][0]+1e-7 and b>=end-1e-7 for a,b in covered):
            shortlist.append(path)
    if not shortlist:return (0,0)
    if dry_run:return len(shortlist),sum(sources[path][1][0] for path in shortlist)
    for path in shortlist:
        k,ref,ino=sources[path];prior['raw'][k]=ref
    prior['movies'].update(movies)
    _save(r,folder,prior)
    base=os.open(data/'sessions',r.DIR)
    try:fd=os.open(jid,r.DIR,dir_fd=base)
    finally:os.close(base)
    done=[];nbytes=0
    try:
        for path in shortlist:
            _,ref,ino=sources[path]
            try:d=os.open(path.parent.name,r.DIR,dir_fd=fd)
            except FileNotFoundError:continue
            try:
                q=os.stat(path.name,dir_fd=d,follow_symlinks=False)
                if not stat.S_ISREG(q.st_mode) or q.st_nlink!=1 or [q.st_size,q.st_mtime_ns]!=ref or q.st_ino!=ino or q.st_mtime>now:
                    continue
                os.unlink(path.name,dir_fd=d);nbytes+=q.st_size;done.append(path)
            except FileNotFoundError:pass
            finally:os.close(d)
    finally:os.close(fd)
    if done:
        try:
            with (folder/'raw-retirement.log').open('a',encoding='utf-8') as out:
                out.write(json.dumps({'time':now,'files':len(done),'bytes':nbytes,
                  'last_second':max(positions[p][1] for p in done),'saved_clips':sorted(saved)})+'\n')
        except OSError:pass
    return len(done),nbytes

def after_render(engine,jid):
    from . import block_retention as r
    data=Path(engine.DATA).absolute()
    if not isinstance(jid,str) or not r.ID.fullmatch(jid) or not enabled(data):return (0,0)
    folder=data/'sessions'/jid
    try:
        rows=r._read_json(folder/'capture-timeline.json')
        if isinstance(rows,list):return r.prune_closed_blocks(engine,jid,folder,rows)
    except (OSError,ValueError):pass
    return (0,0)
