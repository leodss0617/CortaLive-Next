"""Retire only verified, closed raw TS segments not needed by current work."""
from __future__ import annotations

from contextlib import closing
import json
import math
import os
from pathlib import Path
import re
import shlex
import sqlite3
import stat
import threading
import tempfile
import time

ID=re.compile(r'[a-f0-9]{32}')
CONNECTION=re.compile(r'connection_\d{2,}')
SEG=re.compile(r'seg_\d{6,}\.ts')
PIN_RECENT=600.
REEDIT_GRACE=6*3600.
MIN_AGE=180.
MAX_FILES=32
MAX_LEDGER=4*1024*1024
MAX_ROWS=1800
DIR=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW
_gate=threading.Lock()
_sweep_at=0.

def _read_json(path):
    try: fd=os.open(path,os.O_RDONLY|os.O_NONBLOCK|os.O_NOFOLLOW)
    except FileNotFoundError:return None
    try:
        s=os.fstat(fd)
        if not stat.S_ISREG(s.st_mode) or not 0<s.st_size<=MAX_LEDGER:raise ValueError('invalid journal')
        with os.fdopen(os.dup(fd),'rb') as f:
            return json.loads(f.read(MAX_LEDGER+1))
    finally:os.close(fd)

def _db(path):
    if not path.is_file() or path.is_symlink():raise ValueError('unknown database')
    conn=sqlite3.connect(path.absolute().as_uri()+'?mode=ro',uri=True,timeout=.12)
    stop=time.monotonic()+.5
    conn.set_progress_handler(lambda:time.monotonic()>stop,1200)
    conn.row_factory=sqlite3.Row
    return conn

def _bounded_rows(c,sql,params=()):
    rows=c.execute(sql+' LIMIT ?',params+(MAX_ROWS+1,)).fetchall()
    if len(rows)>MAX_ROWS:raise ValueError('too many references')
    return rows

def _number(v):
    if type(v) not in (float,int) or not math.isfinite(v) or v<0:raise ValueError('invalid time')
    return float(v)

def _raw(path,folder):
    if not isinstance(path,str):raise ValueError('invalid source path')
    p=Path(path)
    rel=p.relative_to(folder)
    if len(rel.parts)!=2 or not CONNECTION.fullmatch(rel.parts[0]) or not SEG.fullmatch(rel.name):
        raise ValueError('unknown segment path')
    return p

def _known_paths(obj,folder,*,other=False):
    if not isinstance(obj,list) or not obj or len(obj)>300:raise ValueError('unknown source list')
    out=set()
    for x in obj:
        raw=x.get('path') if isinstance(x,dict) else x
        if type(raw) is not str:raise ValueError('unknown source identity')
        if other and not Path(raw).is_relative_to(folder):continue
        out.add(_raw(raw,folder))
    return out

def _is_mp4(folder,name):
    if type(name) is not str or len(name)>160 or Path(name).name!=name or not name.endswith('.mp4'):return False
    try:
        d=os.open(folder,DIR)
        try: f=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=d)
        finally:os.close(d)
        try:
            st=os.fstat(f)
            return stat.S_ISREG(st.st_mode) and st.st_size>1024 and os.read(f,12)[4:8]==b'ftyp'
        finally:os.close(f)
    except OSError:return False

def _transfer_pins(data,folder):
    root=data/'remote-outgoing'
    if not root.exists() and not root.is_symlink():return set()
    if root.is_symlink() or not root.is_dir():raise ValueError('unknown outgoing transfer')
    refs=set()
    entries=list(root.iterdir())
    if len(entries)>64:raise ValueError('too many outgoing transfers')
    for d in entries:
        if not ID.fullmatch(d.name) or d.is_symlink() or not d.is_dir():
            raise ValueError('unknown outgoing transfer folder')
        p=d/'concat.txt'
        with os.fdopen(os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb') as f:
            st=os.fstat(f.fileno())
            if not stat.S_ISREG(st.st_mode) or not 0<st.st_size<=256*1024:raise ValueError('unknown outgoing list')
            lines=f.read(256*1024+1).decode('utf-8').splitlines()
        for line in lines:
            parts=shlex.split(line)
            if len(parts)!=2 or parts[0]!='file' or not Path(parts[1]).is_absolute():
                raise ValueError('unknown outgoing source')
            path=Path(parts[1])
            if not path.is_relative_to(data/'sessions') or '..' in path.parts:raise ValueError('unknown transfer paths')
            if path.is_relative_to(folder):refs.add(_raw(str(path),folder))
    return refs


def _protected(db, data, jid, folder, timeline, now, active_edit=None):
    pins=_transfer_pins(data,folder)
    by_index={index:path for path,index in timeline.items()}
    pending={}
    for row in _bounded_rows(db,"SELECT id,parent_id,state FROM clip_edits WHERE job_id=?",(jid,)):
        if row['state'] in ('pending','rendering'):pending[row['id']]=row['parent_id']
    if active_edit is not None and active_edit not in pending:
        raise ValueError('active edit not accounted for')
    pending_parents=set(pending.values())
    unproven=set(pending_parents)
    backlog=_read_json(folder/'render-backlog.json')
    if backlog is not None:
        if not isinstance(backlog,dict) or backlog.get('version')!=1 or not isinstance(backlog.get('tasks'),list) or len(backlog['tasks'])>MAX_ROWS:
            raise ValueError('unknown backlog')
        for candidate in backlog['tasks']:
            if not isinstance(candidate,dict):raise ValueError('unknown candidate')
            pins.update(_known_paths(candidate.get('files'),folder))
    for row in _bounded_rows(db, """SELECT o.manifest,c.id,c.job_id,c.filename,c.created
        FROM clip_originals o LEFT JOIN clips c ON c.id=o.clip_id
        WHERE c.job_id=? OR instr(o.manifest,?)>0""", (jid,jid)):
        m=json.loads(row['manifest'])
        if not isinstance(m,dict):raise ValueError('missing clip source')
        if row['job_id']!=jid or m.get('job_id')!=jid:
            pins.update(_known_paths(m.get('files'),folder,other=True))
            continue
        exact=_known_paths(m.get('files'),folder)
        unproven.discard(row['id'])
        pins.update(exact)
        last=max((timeline[p] for p in exact if p in timeline),default=-1)
        if last<0:raise ValueError('source not present in index')
        # A playable output is not a substitute for the original camera.
        # Keep just the exact source plus the four records used by extension edits
        # for as long as the clip references them, not the entire block.
        for i in range(last+1,last+5):
            if i in by_index:pins.add(by_index[i])
    if unproven:raise ValueError('pending edit without source manifest')
    publisher=Path(os.environ.get('CORTALIVE_PUBLISHER_HOME',Path.home()/'.cortalive-publisher-local'))
    with closing(_db(publisher/'queue.sqlite3')) as events:
        for row in _bounded_rows(events,"""SELECT source_manifest_json FROM hybrid_events
            WHERE coalesce(source_manifest_json,'')<>'' AND state NOT IN ('DONE','CANCELLED','STALE','UNAVAILABLE')"""):
            m=json.loads(row[0])
            if not isinstance(m,dict):raise ValueError('unknown transfer')
            pins.update(_known_paths(m.get('files'),folder,other=True))
    return pins

def _cutoff(summary,total,finished):
    if not isinstance(summary,dict):return 0.
    if abs(_number(summary.get('recorded_seconds'))-total)>.05:return 0.
    if finished and (summary.get('current') or {}).get('phase')!='finished':return 0.
    closed=summary.get('recent_closed')
    if not isinstance(closed,list) or not closed or len(closed)>32:return 0.
    cursor=summary.get('current') or {}
    phase=cursor.get('phase')
    if phase not in ('recording','extending','finished'):return 0.
    current_number=cursor.get('number')
    if type(current_number) is not int or current_number<1:return 0.
    current_start=_number(cursor['start_seconds'])
    elapsed=_number(cursor['elapsed_seconds'])
    if abs(current_start+elapsed-total)>.05:return 0.
    last_number=None;last_end=None
    for item in closed:
        if not isinstance(item,dict) or type(item.get('carry_story')) is not bool:raise ValueError('unknown closed block')
        start,end=_number(item['start_seconds']),_number(item['end_seconds'])
        number=item['number']
        if type(number) is not int or number<1 or not start<end<=total+.01:return 0.
        if last_number is not None and (number!=last_number+1 or abs(start-last_end)>.05):return 0.
        last_number,last_end=number,end
    if phase=='finished':
        if last_number!=current_number or abs(last_end-total)>.05:return 0.
        retain=3
    else:
        if last_number!=current_number-1 or abs(last_end-current_start)>.05:return 0.
        retain=2 if elapsed>.05 else 3
    idx=len(closed)-retain
    if idx<=0:return 0.
    while idx>0 and closed[idx-1]['carry_story']:idx-=1
    boundary=_number(closed[idx]['start_seconds'])
    return boundary if finished else max(0.,min(boundary,total-PIN_RECENT))


def _covered_blocks(blocks,windows):
    merged=[]
    for start,end in sorted(windows):
        if end<=start:continue
        if merged and start<=merged[-1][1]+1e-7:
            a,b=merged[-1]
            merged[-1]=(a,max(end,b))
        else:merged.append((start,end))
    return [(start,end) for start,end in blocks
            if any(a<=start+1e-7 and b>=end-1e-7 for a,b in merged)]


def _known_identity(path,retired):
    try:
        st=path.lstat()
        if not stat.S_ISREG(st.st_mode):raise ValueError('different source')
        return (st.st_size,st.st_mtime_ns)
    except FileNotFoundError:
        return retired.get(str(path))

def _load_retired(folder):
    data=_read_json(folder/'retention-retired-v1.json')
    if data is None:return {}
    if not isinstance(data,dict) or data.get('version')!=1 or not isinstance(data.get('sources'),dict):
        raise ValueError('invalid retirement journal')
    out={}
    for f,x in data['sources'].items():
        _raw(f,folder)
        if not isinstance(x,list) or len(x)!=2 or any(type(n) is not int or n<=0 for n in x):
            raise ValueError('invalid retirement identity')
        out[f]=tuple(x)
    return out

def _save_retired(folder,retired):
    raw=json.dumps({'version':1,'sources':retired},separators=(',',':')).encode()
    if len(raw)>MAX_LEDGER:raise ValueError('retirement journal too large')
    with tempfile.NamedTemporaryFile(dir=folder,prefix='.retention-v1-',delete=False) as f:
        temp=Path(f.name)
        try:
            f.write(raw);f.flush();os.fsync(f.fileno())
            os.replace(temp,folder/'retention-retired-v1.json')
        finally:
            temp.unlink(missing_ok=True)

def reviewed_score_windows(completed,minimum,folder=None,retired=None):
    # Only a successful first-pass score below both recorded and current
    # thresholds is a rejection. Missing, failed or zero scores are unknown.
    if type(minimum) is not int or not 0<=minimum<=100:return []
    out=[];cursor=0.
    for item in completed:
        a=cursor;cursor+=_number(item['dur'])
        score=item.get('score'); proof=item.get('score_review')
        if item.get('connection')=='unavailable' or not isinstance(proof,dict):continue
        floor=proof.get('minimum')
        if proof.get('version')!=1 or proof.get('audio_ok') is not True or type(floor) is not int or not 0<=floor<=100:continue
        if type(score) not in (int,float) or not 0<score<min(floor,minimum):continue
        if folder is not None:
            try:
                expected=(proof['size'],proof['mtime_ns'])
                if any(type(i) is not int or i<=0 for i in expected):continue
                if _known_identity(_raw(item['path'],folder),retired or {})!=expected:continue
            except (OSError,TypeError,ValueError,KeyError):continue
        out.append((a,cursor))
    return out

def _verified_windows(db,data,jid,folder,positions,now,retired=None):
    # A score or elapsed time is not review evidence. For the time being only
    # the actual time range saved to a verified primary qualifies.
    rows=_bounded_rows(db,"""SELECT c.filename,c.duration,c.created,o.manifest
         FROM clips c JOIN clip_originals o ON o.clip_id=c.id
         WHERE c.job_id=? AND c.capture_accepted=1 AND coalesce(c.source_platform,'')<>'hybrid'""",(jid,))
    windows=[]
    for row in rows:
        try:
            if now-_number(row['created'])<REEDIT_GRACE or not _is_mp4(data/'clips',row['filename']):continue
            m=json.loads(row['manifest'])
            if m['job_id']!=jid or not 1<=len(m['files'])<=300:continue
            offset=_number(m['offset'])
            duration=min(_number(m['duration']),_number(row['duration']))
            if not 2<=duration<=300:continue
            prev=None;first=None
            for ref in m['files']:
                path=_raw(ref['path'],folder)
                a,b,index=positions[path]
                if _known_identity(path,retired or {})!=(ref['size'],ref['mtime_ns']):raise ValueError('different source')
                if prev is not None and (index!=prev[2]+1 or path.parent!=prev[3] or abs(a-prev[1])>1e-7):
                    raise ValueError('different capture connection')
                if first is None:first=a
                prev=(a,b,index,path.parent)
            if first+offset+duration>prev[1]+1e-7:continue
            windows.append((first+offset,first+offset+duration))
        except (TypeError,ValueError,KeyError,OSError):continue
    return windows


def _unlink(sessionfd,part,name,now,expected=None):
    try:
        d=os.open(part,DIR,dir_fd=sessionfd)
        try:
            row=os.stat(name,dir_fd=d,follow_symlinks=False)
            if not stat.S_ISREG(row.st_mode) or row.st_nlink!=1 or now-row.st_mtime<MIN_AGE:return 0
            if expected is not None and (row.st_size,row.st_mtime_ns)!=expected:return 0
            os.unlink(name,dir_fd=d)
            return row.st_size
        finally:os.close(d)
    except (FileNotFoundError,NotADirectoryError):return 0

def prune_closed_blocks(engine,jid,folder,completed,block_summary=None,*,now=None,sweep_only=False):
    """Run in capture thread after queue reservation, or on a confirmed finished job."""
    from . import render_queue_v28 as queue
    if not isinstance(jid,str) or not ID.fullmatch(jid) or not completed or len(completed)>25000:return (0,0)
    now=time.time() if now is None else now
    data=Path(engine.DATA).absolute()
    folder=Path(folder).absolute()
    if folder!=data/'sessions'/jid:return (0,0)
    # Acquire both guards without blocking: other paths acquire them in
    # opposing orders. Never hold either while decoding or online I/O.
    if not queue._guard.acquire(blocking=False):return (0,0)
    try:
        if not engine.LOCK.acquire(blocking=False):return (0,0)
        try:
            if sweep_only and queue._maintenance:return (0,0)
            status=queue.snapshot()
            local=status['current']
            if any(x.get('job_id')==jid and x.get('kind') not in ('edit','variant') for x in (local,status['remote'],*status['tasks'])):return (0,0)
            active_edit=queue._active_task_id if local.get('job_id')==jid else None
            if local.get('job_id')==jid and (not isinstance(active_edit,str) or not ID.fullmatch(active_edit)):return (0,0)
            marker=_read_json(folder/'story-resume.json')
            with closing(_db(Path(engine.DB))) as db:
                job=db.execute('SELECT state,platform FROM jobs WHERE id=?',(jid,)).fetchone()
                if not job or job['platform']=='hybrid' or job['state'] not in ('CAPTURING','PAUSED','DONE','STOPPED'):return (0,0)
                if sweep_only and job['state'] not in ('PAUSED','DONE','STOPPED'):return (0,0)
                finished=job['state'] in ('DONE','STOPPED')
                if db.execute("SELECT 1 FROM marks WHERE job_id=? AND status IN ('pending','rendering') LIMIT 1",(jid,)).fetchone():return (0,0)
                timeline={};positions={};spans=[];total=0.
                for index,item in enumerate(completed):
                    dur=_number(item['dur'])
                    if not dur:raise ValueError('invalid segment duration')
                    begin=total
                    total+=dur
                    if item.get('connection')=='unavailable':continue
                    path=_raw(item['path'],folder)
                    if path.parent.name!=item.get('connection') or path in timeline:raise ValueError('untrusted segment')
                    timeline[path]=index
                    positions[path]=(begin,total,index)
                    spans.append((total,path))
                summary=_read_json(folder/'live-blocks.json') if block_summary is None else block_summary
                edge=_cutoff(summary,total,finished)
                if not edge:return (0,0)
                if marker is not None and (not isinstance(marker,dict) or _number(marker['end'])-PIN_RECENT<edge):return (0,0)
                eligible=[(_number(block['start_seconds']),_number(block['end_seconds']))
                          for block in summary['recent_closed'] if _number(block['end_seconds'])<=edge]
                if not eligible:return (0,0)
                row=db.execute("""SELECT j.min_score job_score,c.min_score channel_score
                    FROM jobs j LEFT JOIN channel_streams cs ON cs.job_id=j.id
                    LEFT JOIN channels c ON c.id=cs.channel_id WHERE j.id=?
                    ORDER BY cs.detected_at DESC LIMIT 1""",(jid,)).fetchone()
                minimum=next((x for x in row if type(x) is int and 0<=x<=100),None) if row else None
                retired=_load_retired(folder)
                verified=_verified_windows(db,data,jid,folder,positions,now,retired)
                decisions=reviewed_score_windows(completed,minimum,folder,retired)
                covered=_covered_blocks(eligible,verified+decisions)
                if not covered:return (0,0)
                pins=_protected(db,data,jid,folder,timeline,now,active_edit)
            if folder.resolve()!=data.resolve()/'sessions'/jid:return (0,0)
            basefd=os.open(data/'sessions',DIR)
            try:fd=os.open(jid,DIR,dir_fd=basefd)
            finally:os.close(basefd)
            n=b=0
            try:
                removal=[]
                for end,path in spans:
                    if end>edge or len(removal)>=MAX_FILES:break
                    if path in pins:continue
                    begin=positions[path][0]
                    if not any(a<=begin+1e-7 and b>=end-1e-7 for a,b in covered):continue
                    try:st=path.lstat()
                    except FileNotFoundError:continue
                    if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or now-st.st_mtime<MIN_AGE:continue
                    ident=(st.st_size,st.st_mtime_ns)
                    if str(path) in retired and retired[str(path)]!=ident:continue
                    removal.append((path,ident))
                if removal:
                    retired.update((str(path),ident) for path,ident in removal)
                    _save_retired(folder,retired)
                for path,ident in removal:
                    size=_unlink(fd,path.parent.name,path.name,now,expected=ident)
                    if size:n+=1;b+=size
            finally:os.close(fd)
            return n,b
        except (OSError,ValueError,TypeError,KeyError,sqlite3.Error,AttributeError):
            return (0,0)
        finally:engine.LOCK.release()
    finally:queue._guard.release()

def prune_finished_sessions(engine):
    """A small rate-limited sweep; old sessions without block journals are untouched."""
    global _sweep_at
    if not _gate.acquire(blocking=False):return (0,0)
    try:
        now=time.monotonic()
        if now<_sweep_at:return (0,0)
        _sweep_at=now+60
        with closing(_db(Path(engine.DB))) as db:
            jobs=db.execute("SELECT id FROM jobs WHERE state IN ('PAUSED','DONE','STOPPED') ORDER BY updated DESC LIMIT 30").fetchall()
        files=size=visited=0
        for row in jobs:
            jid=row['id']
            if not ID.fullmatch(jid):continue
            folder=Path(engine.DATA).absolute()/'sessions'/jid
            if folder.is_symlink() or not (folder/'live-blocks.json').is_file():continue
            try: ledger=_read_json(folder/'capture-timeline.json')
            except (OSError,ValueError):continue
            if not isinstance(ledger,list):continue
            a,b=prune_closed_blocks(engine,jid,folder,ledger)
            files+=a;size+=b;visited+=1
            if visited>=3:break
        return files,size
    except (OSError,ValueError,sqlite3.Error,AttributeError):return (0,0)
    finally:_gate.release()
