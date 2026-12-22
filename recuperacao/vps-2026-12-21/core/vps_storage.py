"""Combines machine counters with the non-mutating CortaLive inventory."""
import os
from pathlib import Path

def memory(text):
    valid = {'MemTotal', 'MemAvailable', 'SwapTotal', 'SwapFree'}
    values = {}
    for line in text.splitlines():
        key, sep, raw = line.partition(':')
        if sep and key in valid:
            fields = raw.split()
            if len(fields) == 2 and fields[1] == 'kB' and fields[0].isdigit():
                values[key] = int(fields[0]) * 1024
    total, available = values.get('MemTotal'), values.get('MemAvailable')
    if total is None or available is None or not 0 <= available <= total or not total:
        return None
    result = dict(total_bytes=total, available_bytes=available, used_bytes=total-available)
    swap, swap_free = values.get('SwapTotal'), values.get('SwapFree')
    if swap is not None and swap_free is not None and 0 <= swap_free <= swap:
        result.update(swap_total_bytes=swap, swap_used_bytes=swap-swap_free)
    return result

def disk(st):
    total = st.f_frsize * st.f_blocks
    used = st.f_frsize * (st.f_blocks-st.f_bfree)
    free = st.f_frsize * st.f_bavail
    capacity = used+free
    return dict(total_bytes=total, used_bytes=used, free_bytes=free,
                reserved_bytes=max(0,total-capacity),
                used_percent=(100*used+capacity-1)//capacity if capacity else None)

def report(engine):
    from .clip_storage_tools import storage_report
    result = storage_report(engine)
    result['disk'] = disk(os.statvfs(engine.DATA))
    try:
        result['ram'] = memory(Path('/proc/meminfo').read_text())
    except OSError:
        result['ram'] = None
    result['origin'] = 'vps'
    result['manual_cleanup_supported'] = True
    result['raw_session_purge_supported'] = raw_session_enabled()
    result['raw_block_selection_supported'] = raw_session_enabled()
    result['raw_whole_ended_supported'] = raw_session_enabled()
    result['cleanup']['eligible_bytes'] = prune(engine,dry_run=True)['freed_bytes'] if result.get('complete') is True else None
    return result

# Only changes made by this operation are resumed after errors or restart.
from contextlib import closing
import re
import threading
import time

_gate = threading.Lock()

def active():
    return _gate.locked()

def pause(e):
    with e.LOCK, closing(e.db()) as c, c:
        c.execute('BEGIN IMMEDIATE')
        c.execute('CREATE TABLE IF NOT EXISTS vps_cleanup_paused (id TEXT PRIMARY KEY, prior TEXT NOT NULL)')
        for row in c.execute("""SELECT id,state FROM jobs WHERE stop=0 AND pause_requested=0
            AND state IN ('QUEUED','CONNECTING','CAPTURING','RECONNECTING','ANALYZING','RENDERING')""").fetchall():
            jid, prior = row['id'],row['state']
            c.execute('INSERT OR IGNORE INTO vps_cleanup_paused VALUES (?,?)',(jid,prior))
            state='PAUSING' if jid in e._MONITOR_BUSY else 'PAUSED'
            c.execute('UPDATE jobs SET state=?,pause_requested=1,message=?,updated=? WHERE id=?',
                      (state,'Pausa para limpeza da VPS',time.time(),jid))

def resume(e, *, boot=False):
    with e.LOCK, closing(e.db()) as c, c:
        c.execute('BEGIN IMMEDIATE')
        c.execute('CREATE TABLE IF NOT EXISTS vps_cleanup_paused (id TEXT PRIMARY KEY, prior TEXT NOT NULL)')
        for row in c.execute('SELECT id,prior FROM vps_cleanup_paused').fetchall():
            jid=row['id']
            state='QUEUED'
            c.execute("""UPDATE jobs SET state=CASE WHEN state='PAUSED' THEN 'QUEUED' ELSE ? END,
                pause_requested=0,message=?,updated=? WHERE id=? AND stop=0 AND pause_requested=1
                AND state IN ('PAUSED','PAUSING')""",(state,'Retomando após a limpeza da VPS',time.time(),jid))
            c.execute('DELETE FROM vps_cleanup_paused WHERE id=?',(jid,))

def wait_for(e, predicate, timeout):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        if predicate():return
        time.sleep(.2)
    raise ValueError('A VPS não terminou de pausar a tarefa. Nada foi apagado.')

def captures_idle(e):
    with e.LOCK:return not e._MONITOR_BUSY

def prune(e,*,dry_run=False):
    from . import block_retention as retention
    count=freed=0
    for row in e.qry("SELECT id FROM jobs WHERE state IN ('PAUSED','DONE','STOPPED') ORDER BY updated DESC LIMIT 30"):
        jid=row['id']
        if not retention.ID.fullmatch(jid):continue
        folder=Path(e.DATA)/'sessions'/jid
        ledger=retention._read_json(folder/'capture-timeline.json')
        if not isinstance(ledger,list):continue
        n,b=retention.prune_closed_blocks(e,jid,folder,ledger,manual_storage=True,dry_run=dry_run)
        count+=n;freed+=b
    return dict(removed_segments=count,freed_bytes=freed,preserved_blocks=3)

def cleanup(e):
    from . import render_queue_v28 as q
    if not _gate.acquire(False):raise ValueError('Já existe uma limpeza em andamento.')
    paused=False
    try:
        q.storage_pause()
        wait_for(e,q.storage_idle,45)
        paused=True
        pause(e)
        wait_for(e,lambda: captures_idle(e),35)
        return prune(e)
    finally:
        try:
            if paused:resume(e)
        finally:
            q.storage_resume()
            _gate.release()

def raw_session_enabled():
    return os.environ.get('CORTALIVE_RAW_SESSION_PURGE') == '1'


def _raw_plan(e, db, jid, folder, session_fd):
    from . import block_retention as r, live_blocks, story_cursor
    import bisect
    import stat
    import hashlib
    job = db.execute('SELECT state,platform,updated FROM jobs WHERE id=?',(jid,)).fetchone()
    if not job or job['state'] not in ('DONE','STOPPED') or job['platform']=='hybrid':
        raise ValueError('Escolha uma gravação encerrada para apagar blocos antigos.')
    if db.execute("SELECT 1 FROM marks WHERE job_id=? AND lower(status) IN ('pending','rendering')",(jid,)).fetchone():
        raise ValueError('Há cortes pendentes nesta gravação.')
    ledger = r._read_json(folder/'capture-timeline.json')
    summary = live_blocks.read_summary(folder)
    if not isinstance(ledger,list) or not 0<len(ledger)<=25000 or not summary or summary['current']['phase']!='finished':
        raise ValueError('Não foi possível confirmar os três últimos blocos. Nenhum trecho pode ser apagado.')
    closed = summary['recent_closed']
    total=0.; timeline={}; rows=[]
    for index,item in enumerate(ledger):
        length=r._number(item['dur'])
        if length<=0:raise ValueError('Trecho bruto sem duração confirmada.')
        start=total;total+=length
        if item.get('connection')=='unavailable':continue
        path=r._raw(item['path'],folder)
        if item.get('connection')!=path.parent.name or path in timeline:raise ValueError('A ordem dos trechos não pode ser confirmada.')
        timeline[path]=index; rows.append((start,total,path))
    if (abs(total-summary['recorded_seconds'])>.04 or not closed or closed[-1]['number']!=summary['current']['number']
        or abs(closed[-1]['end_seconds']-total)>.04
        or any(b['number']!=a['number']+1 or abs(a['end_seconds']-b['start_seconds'])>.04 for a,b in zip(closed,closed[1:]))):
        raise ValueError('A ordem dos blocos não pode ser confirmada. Nenhum trecho pode ser apagado.')
    old=closed[:-3]
    protect_edge=closed[-3]['start_seconds'] if len(closed)>3 else 0.
    story_edge=story_cursor.retirement_edge(folder,protect_edge,story_cursor.delivered_set(db))
    anchor=r._read_json(folder/'story-resume.json')
    if anchor is not None:
        story_edge=min(story_edge,max(0.,r._number(anchor['end'])-r.PIN_RECENT))
    clips=r._bounded_rows(db,'SELECT id,filename FROM clips WHERE job_id=?',(jid,))
    saved=frozenset(c['id'] for c in clips if r._is_mp4(Path(e.DATA)/'clips',c['filename']))
    pins=r._protected(db,Path(e.DATA).absolute(),jid,folder,timeline,time.time(),saved=saved)
    histories=[]
    for row in r._bounded_rows(db,'''SELECT o.manifest,c.id FROM clip_originals o JOIN clips c ON c.id=o.clip_id
                                      WHERE c.job_id=?''',(jid,)):
        if row['id'] not in saved:continue
        import json
        manifest=json.loads(row['manifest'])
        if manifest['job_id']==jid:
            histories.append(r._known_paths(manifest['files'],folder))
    ends=[b['end_seconds'] for b in old]
    byblock={}
    skipped=0
    with os.scandir(session_fd) as dirs:
        known_dirs={d.name for d in dirs if d.is_dir(follow_symlinks=False) and r.CONNECTION.fullmatch(d.name)}
    cutoff=min(protect_edge,story_edge)
    now=time.time()
    for begin,end,path in rows:
        if end>protect_edge or not old:break
        i=bisect.bisect_left(ends,end-.000001)
        if i==len(old) or begin+.000001<old[i]['start_seconds']:continue
        if path.parent.name not in known_dirs:continue
        try:
            with closing(_Directory(path.parent.name,session_fd,r.DIR)) as conn:
                st=os.stat(path.name,dir_fd=conn.fd,follow_symlinks=False)
        except FileNotFoundError:
            continue
        if (end>cutoff or path in pins or not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or not st.st_size
            or now-st.st_mtime<r.MIN_AGE):
            skipped+=1;continue
        byblock.setdefault(i,[]).append((path.parent.name,path.name,_identity(st)))
    blocks=[]; grouped={}
    for i,entries in byblock.items():
        block=old[i]
        paths={folder/part/name for part,name,_ in entries}
        fingerprint=repr(('manual-block-v1',jid,job['state'],job['updated'],block,protect_edge,entries)).encode()
        revision=hashlib.sha256(fingerprint).hexdigest()
        grouped[revision]=entries
        blocks.append(dict(number=block['number'],bytes=sum(identity[2] for _,_,identity in entries),segments=len(entries),
                           start_seconds=block['start_seconds'],end_seconds=block['end_seconds'],
                           reedit_count=sum(not paths.isdisjoint(h) for h in histories),revision=revision))
    # This all-blocks revision is also compatible with existing clients;
    # it never includes current/newest or unsafe files.
    all_entries=[entry for group in grouped.values() for entry in group]
    revision=hashlib.sha256(repr(('manual-all-v1',jid,tuple(grouped))).encode()).hexdigest()
    grouped[revision]=all_entries
    doc=dict(job_id=jid,bytes=sum(b['bytes'] for b in blocks),segments=len(all_entries),revision=revision,
             blocks=blocks,preserved_blocks=min(3,len(closed)),skipped_segments=skipped)
    return doc,grouped


def _whole_ended_plan(e, db, jid, session_fd, queue_status):
    from . import block_retention as r
    import hashlib
    import stat
    if e._MONITOR_BUSY or queue_status['current'].get('job_id') or queue_status['remote'] or queue_status['tasks']:
        return None, []
    job=db.execute("SELECT state,platform,updated FROM jobs WHERE id=?",(jid,)).fetchone()
    if (not job or job['state'] not in ('DONE','STOPPED') or job['platform']=='hybrid'
        or db.execute("SELECT 1 FROM jobs WHERE state NOT IN ('DONE','STOPPED') LIMIT 1").fetchone()
        or db.execute("SELECT 1 FROM marks WHERE job_id=? AND lower(status) IN ('pending','rendering')",(jid,)).fetchone()):
        return None, []
    with os.scandir(session_fd) as children:
        names=sorted(d.name for d in children if r.CONNECTION.fullmatch(d.name) and d.is_dir(follow_symlinks=False))
    entries=[]
    for name in names:
        with closing(_Directory(name,session_fd,r.DIR)) as conn, os.scandir(conn.fd) as files:
            for f in files:
                if not re.fullmatch(r'seg_\d+\.ts',f.name):continue
                st=f.stat(follow_symlinks=False)
                if stat.S_ISREG(st.st_mode):
                    entries.append((name,f.name,_identity(st)))
                    if len(entries)>25000:raise ValueError('Gravação muito grande para confirmar em uma única operação.')
    entries.sort()
    fingerprint=hashlib.sha256(repr(('whole-ended-v1',jid,job['state'],job['updated'],entries)).encode()).hexdigest()
    shared=sum(x[2][6]>1 for x in entries)
    return dict(revision=fingerprint,segments=len(entries),bytes=sum(x[2][2] for x in entries),
                freeable_bytes=sum(x[2][2] for x in entries if x[2][6]==1),shared_segments=shared),entries


def _identity(st):
    return (st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns,st.st_mode,st.st_nlink)


class _Directory:
    def __init__(self, name, parent, flags):
        self.fd=os.open(name,flags,dir_fd=parent)
    def close(self):
        os.close(self.fd)


def _raw_session(e,jid,revision=None):
    from . import block_retention as r,render_queue_v28 as queue
    import hmac
    if not raw_session_enabled() or not isinstance(jid,str) or not r.ID.fullmatch(jid):
        raise ValueError('Gravação indisponível para exclusão manual.')
    if not _gate.acquire(False):
        raise ValueError('Já existe uma limpeza em andamento.')
    try:
        # Match the nonblocking retention lock order. Never pause another recording.
        if not queue._guard.acquire(False):
            raise ValueError('O motor está ocupado. Confira de novo quando estiver livre.')
        try:
            if not e.LOCK.acquire(False):
                raise ValueError('O motor está ocupado. Confira de novo quando estiver livre.')
            try:
                if jid in e._MONITOR_BUSY:
                    raise ValueError('Esta gravação ainda está em andamento. Escolha outra já encerrada.')
                status=queue.snapshot()
                if queue._storage_starting or any(task.get('job_id')==jid for task in (status['current'],status['remote'],*status['tasks'])):
                    raise ValueError('Essa gravação ainda tem trabalho na fila da VPS.')
                data=Path(e.DATA).absolute()
                folder=data/'sessions'/jid
                with closing(r._db(Path(e.DB))) as db, closing(_Directory(str(data/'sessions'),None,r.DIR)) as base, closing(_Directory(jid,base.fd,r.DIR)) as session:
                    whole,all_raw=_whole_ended_plan(e,db,jid,session.fd,status)
                    if revision is not None and whole and hmac.compare_digest(whole['revision'],revision):
                        groups={whole['revision']:all_raw}
                    else:
                        plan,groups=_raw_plan(e,db,jid,folder,session.fd)
                        plan['whole']=whole
                    if revision is None:
                        return plan
                    entries=next((rows for key,rows in groups.items() if hmac.compare_digest(key,revision)),())
                    if not entries:
                        raise ValueError('A prévia mudou ou não há trechos. Atualize antes de apagar.')
                    removed=freed=0
                    updated_links={}
                    try:
                        for part,name,expected in entries:
                            with closing(_Directory(part,session.fd,r.DIR)) as conn:
                                current=updated_links.get(expected[:2],expected)
                                fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=conn.fd)
                                try:
                                    if (_identity(os.fstat(fd))!=current
                                        or _identity(os.stat(name,dir_fd=conn.fd,follow_symlinks=False))!=current):
                                        break
                                    os.unlink(name,dir_fd=conn.fd)
                                    updated_links[expected[:2]]=_identity(os.fstat(fd))
                                finally:
                                    os.close(fd)
                            removed+=1
                            freed+=current[2] if current[6]==1 else 0
                    except OSError:
                        pass
                    return dict(removed_segments=removed,freed_bytes=freed,complete=removed==len(entries))
            finally:
                e.LOCK.release()
        finally:
            queue._guard.release()
    finally:
        _gate.release()


def raw_session_preview(e,jid):
    return _raw_session(e,jid)


def delete_raw_session(e,jid,revision):
    if not isinstance(revision,str) or not re.fullmatch(r'[a-f0-9]{64}',revision):
        raise ValueError('Faça uma prévia antes de excluir os trechos.')
    return _raw_session(e,jid,revision)
