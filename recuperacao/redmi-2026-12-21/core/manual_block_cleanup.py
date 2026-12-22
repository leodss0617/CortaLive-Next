"""Conservative, expressly requested cleanup of old capture files."""
from contextlib import closing
import json, os, sqlite3, stat, tempfile, threading, time
from pathlib import Path
from . import block_retention as br, render_queue_v28 as queue, remote_render

_lock=threading.Lock()
ACTIVE=('QUEUED','CONNECTING','CAPTURING','RECONNECTING','ANALYZING','RENDERING')
WATCH_SECONDS=95

def _pause_captures(e):
    with e.LOCK, closing(e.db()) as db, db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('CREATE TABLE IF NOT EXISTS storage_cleanup_pause (id TEXT PRIMARY KEY)')
        jobs=[r['id'] for r in db.execute("SELECT id FROM jobs WHERE stop=0 AND pause_requested=0 AND state IN (?,?,?,?,?,?)",ACTIVE)]
        for jid in jobs:
            db.execute('INSERT OR IGNORE INTO storage_cleanup_pause VALUES (?)',(jid,))
            state='PAUSING' if jid in e._MONITOR_BUSY else 'PAUSED'
            db.execute('UPDATE jobs SET pause_requested=1,state=?,message=?,updated=? WHERE id=?',
                       (state,'Pausa para limpeza de blocos',time.time(),jid))
        return jobs

def _resume_captures(e, ids=None):
    with e.LOCK, closing(e.db()) as db, db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('CREATE TABLE IF NOT EXISTS storage_cleanup_pause (id TEXT PRIMARY KEY)')
        if ids is None:ids=[row['id'] for row in db.execute('SELECT id FROM storage_cleanup_pause')]
        for jid in ids:
            db.execute("""UPDATE jobs SET state=CASE WHEN state='PAUSED' THEN 'QUEUED' ELSE state END,
                pause_requested=0,message='Retomando após limpeza de blocos',updated=?
                WHERE id=? AND pause_requested=1 AND stop=0 AND state IN ('PAUSED','PAUSING')""",(time.time(),jid))
            db.execute('DELETE FROM storage_cleanup_pause WHERE id=?',(jid,))

def _quiesce(e, remote_id):
    deadline=time.monotonic()+WATCH_SECONDS
    # Contact the worker immediately; a delayed upload with this ID must also be rejected.
    remote_done=not remote_id
    cfg=remote_render.client_config() if remote_id else None
    if remote_id and (not cfg or not br.ID.fullmatch(remote_id)):
        raise ValueError('Não consegui confirmar o cancelamento na VPS. Nada foi apagado.')
    next_poll=0
    while time.monotonic()<deadline:
        with e.LOCK:
            captures=bool(e._MONITOR_BUSY)
        if not remote_done and time.monotonic()>=next_poll:
            try: remote_done=remote_render.cancel_remote(cfg,remote_id)
            except (OSError,ValueError):pass
            next_poll=time.monotonic()+1
        if not captures and remote_done and queue.maintenance_idle():return
        time.sleep(.2)
    raise ValueError('As capturas ou edições ainda não pararam. Nada foi apagado.')

def _planned(folder, spans, edge, pins, now):
    out=[]
    for p,(a,b) in spans.items():
        if b>edge+1e-7 or p in pins:continue
        try:
            if br._raw(str(p),folder)!=p:continue
            st=p.lstat()
        except (FileNotFoundError,ValueError):continue
        if stat.S_ISREG(st.st_mode) and st.st_nlink==1 and st.st_size>0 and now-st.st_mtime>=br.MIN_AGE:
            out.append((p,(st.st_size,st.st_mtime_ns)))
    return out

def _apply(folder, planned, now):
    fd=os.open(folder,br.DIR)
    n=size=0
    try:
        for p,identity in planned:
            try: freed=br._unlink(fd,p.parent.name,p.name,now,expected=identity)
            except OSError:continue
            n+=bool(freed);size+=freed
    finally:os.close(fd)
    return n,size

def _plan_session(e, db, folder, job, now, *, audit=None):
    if folder.is_symlink() or folder.resolve()!=Path(e.DATA).resolve()/'sessions'/job['id']:
        raise ValueError('Sessão não reconhecida')
    summary=br._read_json(folder/'live-blocks.json')
    if not summary:return []
    ledger=br._read_json(folder/'capture-timeline.json')
    if not isinstance(ledger,list) or not 0<len(ledger)<=25000:
        raise ValueError('Índice da gravação indisponível')
    total=0.; index={}; spans={}
    for i,row in enumerate(ledger):
        dur=br._number(row['dur']); start=total;total+=dur
        if not dur:raise ValueError('Duração inválida')
        if row.get('connection')=='unavailable':continue
        p=br._raw(row['path'],folder)
        if p.parent.name!=row.get('connection') or p in index:raise ValueError('Índice inconsistente')
        index[p]=i;spans[p]=(start,total)
    fin=(summary.get('current') or {}).get('phase')=='finished'
    edge=br._cutoff(summary,total,fin)
    if not edge:
        if (summary.get('current') or {}).get('number',0)>3:
            raise ValueError('Limite dos blocos não confirmado')
        return []
    retain_edge=edge
    marker=br._read_json(folder/'story-resume.json')
    if marker is not None:
        edge=min(edge,br._number(marker['end'])-br.PIN_RECENT)
    deadline=time.monotonic()+1.5
    db.set_progress_handler(lambda:time.monotonic()>deadline,1200)
    if db.execute("SELECT 1 FROM marks WHERE job_id=? AND status IN ('pending','rendering') LIMIT 1",(job['id'],)).fetchone():
        raise ValueError('Marcação pendente protegida')
    pins=br._protected(db,Path(e.DATA),job['id'],folder,index,now)
    planned=_planned(folder,spans,edge,pins,now)
    if audit is not None:
        older=[p for p,(_,end) in spans.items() if end<=retain_edge+1e-7 and p.is_file()]
        protected=sum(1 for p in older if p in pins or spans[p][1]>edge+1e-7)
        audit.update(old_segments=len(older),protected_segments=protected,eligible_segments=len(planned))
    return planned

def last_report(e):
    try:
        result=br._read_json(Path(e.DATA)/'manual-cleanup-last.json')
        if isinstance(result,dict) and result.get('version')==1 and type(result.get('removed_segments')) is int:
            return result
    except (ValueError,OSError,TypeError):
        pass
    return None

def _save_report(e,result):
    folder=Path(e.DATA)
    dest=folder/'manual-cleanup-last.json'
    fd,tm=tempfile.mkstemp(prefix='.manual-cleanup-',dir=folder)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as out:
            json.dump(result,out,ensure_ascii=False)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tm,dest)
    finally:
        try:os.unlink(tm)
        except FileNotFoundError:pass

def _prune_all(e):
    paths=[];warnings=[];reports=[]
    root=Path(e.DATA)/'sessions'
    now=time.time()
    if not root.is_dir() or root.is_symlink():raise ValueError('Pasta de gravações indisponível.')
    for folder in sorted(root.iterdir()):
        if not br.ID.fullmatch(folder.name) or not (folder/'live-blocks.json').is_file():continue
        label='Sessão '+folder.name[:6]
        audit={'label':label,'old_segments':0,'protected_segments':0,'eligible_segments':0,'removed_segments':0,'freed_bytes':0,'complete':False}
        try:
            # Each session starts with a fresh read deadline, even after a slow preceding scan.
            with closing(br._db(Path(e.DB))) as db:
                job=db.execute('SELECT id,state,platform FROM jobs WHERE id=?',(folder.name,)).fetchone()
                if not job or job['platform']=='hybrid':continue
                try:
                    row=db.execute("""SELECT c.handle FROM channel_streams s JOIN channels c ON c.id=s.channel_id
                     WHERE s.job_id=? ORDER BY s.detected_at DESC LIMIT 1""",(folder.name,)).fetchone()
                    if row and row[0]:label=str(row[0])[:70];audit['label']=label
                except sqlite3.Error:pass
                if job['state'] in ACTIVE or job['state']=='PAUSING':
                    warnings.append(label+': captura ainda ativa; preservada.')
                else:
                    batch=_plan_session(e,db,folder,job,now,audit=audit)
                    audit['complete']=True
                    if batch:paths.append((folder,batch,audit))
        except sqlite3.OperationalError:
            warnings.append(label+': verificação interrompida. Esta gravação foi preservada.')
        except (ValueError,OSError,sqlite3.Error,TypeError,KeyError,AttributeError):
            warnings.append(label+': não foi possível verificar todos os blocos ou suas dependências. Gravação preservada.')
        reports.append(audit)
    if not queue.maintenance_idle():raise ValueError('Outra edição entrou em execução. Nada foi apagado.')
    n=size=0
    for folder,batch,audit in paths:
        try:a,b=_apply(folder,batch,now)
        except OSError:a,b=0,0
        n+=a;size+=b
        audit.update(removed_segments=a,freed_bytes=b)
        if a!=len(batch):
            audit['complete']=False
            warnings.append(audit['label']+': alguns trechos mudaram durante a limpeza e foram preservados.')
    result=dict(version=1,finished_at=time.time(),removed_segments=n,freed_bytes=size,preserved_blocks=3,
        protected_segments=sum(x['protected_segments'] for x in reports),sessions=reports,
        complete=all(x['complete'] for x in reports),warnings=list(dict.fromkeys(warnings)))
    try:_save_report(e,result)
    except OSError:result['warnings'].append('Não consegui salvar o histórico da limpeza; os totais acima são desta execução.')
    return result

def run(e):
    if not _lock.acquire(False):raise ValueError('Já existe uma limpeza em andamento.')
    paused=[]; gated=False
    try:
        remote_id=queue.maintenance_begin()
        gated=True
        paused=_pause_captures(e)
        _quiesce(e,remote_id)
        with e.LOCK:
            if e._MONITOR_BUSY:raise ValueError('Uma captura ainda está ativa. Nada foi apagado.')
            return _prune_all(e)
    finally:
        try:
            if paused:_resume_captures(e,paused)
        finally:
            if gated:queue.maintenance_end()
            _lock.release()

def active():
    return _lock.locked()

