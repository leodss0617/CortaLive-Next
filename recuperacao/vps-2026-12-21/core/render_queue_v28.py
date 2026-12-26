"""Non-blocking, manual-first clip rendering for CortaLive.
Capture threads never wait for a multi-minute video edit.
"""
from __future__ import annotations
import heapq
import itertools
import hashlib
import json
import os
import threading
import time
from pathlib import Path
from .heavy_work import WorkUnavailable,heavy_work_slot
from .context_v27 import EditorialSkip, MAX_STORY_SECONDS

_guard=threading.RLock()
_condition=threading.Condition(_guard)
_heap=[]
_keys=set()
_serial=itertools.count()
_started=False
_engine=None
_current={'kind':None,'task_id':None,'job_id':None,'progress':0,'note':'','cancelable':False,'cancel_requested':False,'cancel_event':None}
_remote_current={}
_storage_hold=False
_storage_starting=False

def storage_pause():
    global _storage_hold
    with _condition:
        _storage_hold=True

def storage_idle():
    with _condition:return not (_storage_starting or _current['kind'] or _remote_current)

def storage_resume():
    global _storage_hold
    with _condition:
        _storage_hold=False
        _condition.notify_all()

_last_result={}
_last_result_kind=None
_active_task_id=None
_remote_available=False
_remote_attempted=set()
_verified_auto_retries=set()
_preview_options={}
_preview_lock=threading.Lock()
MAX_AUTO_PENDING=1
MAX_AUTO_SOURCE_AGE=720
MAX_STORY_TAIL_AGE=840
RESOURCE_WAIT_SECONDS=20.0
RETRY_BASE_SECONDS=2.0
RETRY_MAX_SECONDS=60.0
_retry_attempts={}
_retry_at={}

STORY_KINDS=('storyauto','storymanual')
MANUAL_KINDS=('manual','storymanual')

def snapshot():
    with _guard:
        current={k:v for k,v in _current.items() if k!='cancel_event'}
        tasks=[{'kind':task[0], 'task_id':task[2] if task[0] in STORY_KINDS or task[0] in MANUAL_KINDS else None,
                'job_id':task[1], 'cancelable':task[0] in MANUAL_KINDS}
               for _,_,task in sorted(_heap)]
        return {'current':current,'remote':dict(_remote_current),'last_result':dict(_last_result),'queued':len(_heap),
                'manual_queued':sum(t[2][0] in MANUAL_KINDS for t in _heap),
                'tasks':tasks}


def diagnostic_queue():
    """Internal read-only snapshot separate from the updater's status contract."""
    with _guard:
        active=[]
        if _current.get('kind'):
            active.append((dict(kind='edit' if _current['kind']=='variant' else _current['kind'],task_id=_active_task_id,job_id=_current['job_id'],
                                note=_current['note'],progress=_current['progress']),True))
        if _remote_current:
            active.append(({k:_remote_current.get(k) for k in ('kind','task_id','job_id','note','progress')},True))
        queued=[(dict(kind='edit' if t[0]=='variant' else t[0],task_id=t[2],job_id=t[1]),False) for _,_,t in sorted(_heap)[:24]]
        return {'tasks':active+queued,'last':{**_last_result,'kind':_last_result_kind}}


def _record_result(engine,task,state,message):
    """Report a saved clip only when the database and video agree."""
    global _last_result_kind
    kind,jid,ident=task[:3]
    if state=='saved':
        row=engine.qry('SELECT filename FROM clips WHERE id=?',(ident,),True)
        path=engine.DATA/'clips'/row['filename'] if row else None
        if not path or not path.is_file() or path.stat().st_size<=0:
            state='failed';message='Arquivo final não confirmado na galeria.'
    with _guard:
        _last_result.clear()
        _last_result_kind=kind
        _last_result.update(state=state,clip_id=ident,job_id=jid,message=message,at=time.time())

def _task_key(task):
    kind, jid, ident = task[:3]
    return f'{kind}:{ident}' if kind in ('manual','edit','variant','storymanual') else f'{kind}:{jid}:{ident}'


def _append_render_event(engine, jid, phase, state, elapsed=None, reason=None):
    data_dir=getattr(engine,'DATA',None)
    if data_dir is None:return
    folder=data_dir/'sessions'/jid
    try:
        folder.mkdir(parents=True,exist_ok=True)
        event=f'{time.strftime("%Y-%m-%dT%H:%M:%S%z")} phase={phase} state={state}'
        if elapsed is not None:event+=f' elapsed_s={max(0.0,elapsed):.3f}'
        if reason:event+=f' reason={str(reason).replace(chr(10), " ")[:180]}'
        with (folder/'render.log').open('a',encoding='utf-8') as out:
            out.write(event+'\n')
    except OSError:
        pass


def _backlog_path(engine, jid):
    return engine.DATA/'sessions'/jid/'render-backlog.json'


def _read_auto_backlog(path):
    try:
        payload=json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(payload,dict) or payload.get('version') != 1 or not isinstance(payload.get('tasks'),list):return None
        if len(payload['tasks'])>10000 or any(not isinstance(item,dict) for item in payload['tasks']):return None
        return payload['tasks']
    except (OSError,ValueError,TypeError,AttributeError):
        return None


def _write_auto_backlog(path, items):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_name(f'.{path.name}.{os.getpid()}.{threading.get_ident()}.tmp')
    try:
        with tmp.open('w',encoding='utf-8') as out:
            json.dump({'version':1,'tasks':items},out,separators=(',',':'),allow_nan=False)
            out.flush();os.fsync(out.fileno())
        os.replace(tmp,path)
    finally:
        tmp.unlink(missing_ok=True)


def _file_identity(path,folder):
    try:
        p=Path(path)
        if not p.is_absolute() or p.is_symlink() or p.resolve(strict=True)!=p or not p.is_relative_to(folder):
            return None
        st=p.stat()
        if not p.is_file() or st.st_size<=0:
            return None
        return {'size':st.st_size,'mtime_ns':st.st_mtime_ns,'ctime_ns':st.st_ctime_ns,
                'ino':st.st_ino,'dev':st.st_dev}
    except (OSError,ValueError,TypeError):
        return None


def auto_retry_candidate(engine,jid,ident):
    """Only explicit retries with the same capture files. Old records lack proof."""
    import math,re
    if not all(isinstance(x,str) and re.fullmatch(r'[a-f0-9]{32}',x) for x in (jid,ident)):
        return None
    folder=engine.DATA/'sessions'/jid
    if folder.is_symlink():
        return None
    path=_backlog_path(engine,jid)
    try:
        if path.is_symlink() or path.stat().st_size>4*1024*1024:
            return None
        items=_read_auto_backlog(path) or []
        matches=[x for x in items if x.get('id')==ident]
        if len(matches)!=1:return None
        row=matches[0]
        sources,proof=row['files'],row['source_identity']
        if not isinstance(sources,list) or not isinstance(proof,list) or not 1<=len(sources)==len(proof)<=100:
            return None
        if not all(isinstance(x,str) for x in sources) or len(set(sources))!=len(sources):
            return None
        root=folder.resolve()
        for source,identity in zip(sources,proof):
            if not identity or _file_identity(source,root)!=identity:return None
        offset,duration,score=(float(row[x]) for x in ('offset','duration','score'))
        if not all(map(math.isfinite,(offset,duration,score))) or not (offset>=0 and 2<=duration<=600 and 0<=score<=100):
            return None
        return ('auto',jid,ident,tuple(map(Path,sources)),offset,duration,score)
    except (OSError,TypeError,ValueError,KeyError,OverflowError):
        return None


def enqueue_verified_auto_retry(engine,jid,ident):
    """Reserve one explicit retry and ensure it remains local and checked."""
    task=auto_retry_candidate(engine,jid,ident)
    if not task:return False
    key=_task_key(task)
    def pin():
        with _guard:_verified_auto_retries.add(key)
    return _enqueue(10,key,task,pin)


def _persist_auto_candidate(engine, task, reason, refresh_identity=False):
    kind,jid,ident,files,offset,duration,score=task
    path=_backlog_path(engine,jid)
    with _guard:
        items=_read_auto_backlog(path) if path.exists() else []
        if items is None:
            _append_render_event(engine,jid,'backlog','invalid',reason='existing backlog JSON unreadable')
            return False
        record={'id':str(ident),'files':[str(x) for x in files],
                'offset':float(offset),'duration':float(duration),'score':float(score),
                'last_error':str(reason)[:180]}
        existing=next((item for item in items if item.get('id')==str(ident)),None)
        if existing is None:
            folder=path.parent
            if not folder.is_symlink() and 1<=len(files)<=100:
                proof=[_file_identity(f,folder.resolve()) for f in files]
                if all(proof):record['source_identity']=proof
            items.append(record)
        else:
            # Never bless a changed capture or retrofit unverifiable legacy data.
            if any(existing.get(k)!=record[k] for k in ('files','offset','duration','score')):
                existing.pop('source_identity',None)
            if refresh_identity and not path.parent.is_symlink():
                proof=[_file_identity(f,path.parent.resolve()) for f in files]
                if proof and all(proof):record['source_identity']=proof
            existing.update(record)
        try:_write_auto_backlog(path,items)
        except (OSError,TypeError,ValueError):
            _append_render_event(engine,jid,'backlog','write_failed',reason='não foi possível persistir candidato')
            return False
    _append_render_event(engine,jid,'backlog','saved',reason=reason)
    return True


def _remove_auto_candidate(engine, task):
    jid,ident=task[1],str(task[2]);path=_backlog_path(engine,jid)
    with _guard:
        items=_read_auto_backlog(path)
        if items is None:return False
        remaining=[item for item in items if str(item.get('id'))!=ident]
        try:
            if remaining:_write_auto_backlog(path,remaining)
            else:path.unlink(missing_ok=True)
        except OSError:return False
    return True


def recover_auto_backlog(engine, job_id, explicit=False):
    path=_backlog_path(engine,job_id)
    items=_read_auto_backlog(path)
    if items is None:return 0
    folder=(engine.DATA/'sessions'/job_id).resolve()
    recovered=0
    for item in items:
        if not explicit and 'qualidade visual reprovada' in str(item.get('last_error','')).casefold():continue
        try:
            ident=str(item['id'])
            files=tuple(Path(name).resolve(strict=True) for name in item['files'])
            if not ident or not files or any(not Path(name).is_relative_to(folder) for name in files):continue
            offset=float(item['offset']);duration=float(item['duration']);score=float(item['score'])
            if not all(map(__import__('math').isfinite,(offset,duration,score))) or duration<=0:continue
        except (KeyError,TypeError,ValueError,OSError):
            continue
        task=('auto',job_id,ident,files,offset,duration,score)
        if _enqueue(10,f'auto:{job_id}:{ident}',task):recovered+=1
    if recovered:_append_render_event(engine,job_id,'backlog','recovered',reason=f'candidatos={recovered}')
    return recovered


def recover_all_auto_backlogs(engine):
    root=engine.DATA/'sessions'
    if not root.is_dir():return 0
    recovered=0
    for path in root.glob('*/render-backlog.json'):
        jid=path.parent.name
        job=engine.qry('SELECT state,updated FROM jobs WHERE id=?',(jid,),True)
        # Preserve files/backlog for explicit recovery, but do not revive
        # intentionally stopped or hours-old broadcasts during a normal boot.
        if not job or job['state']=='STOPPED' or (job['state']=='DONE' and time.time()-job['updated']>MAX_STORY_TAIL_AGE):continue
        recovered+=recover_auto_backlog(engine,jid)
    return recovered

def _wait_for_resources(engine, cancel_event):
    mode=engine.RESOURCE_MODE
    started=time.monotonic()
    update_progress(1,'Aguardando recursos para o corte')
    _append_render_event(engine,_current.get('job_id') or 'unknown','resource_wait','start')
    def release_under_pressure(state):
        if state.get('enabled') and state.get('pressure') == 'high':
            with engine.TRANSCRIBE_LOCK:
                mode.release_idle_caches(engine.MODEL_CACHE.clear)
    ready=mode.wait_until_ready(cancel_event,timeout=RESOURCE_WAIT_SECONDS,
                                on_deferred=release_under_pressure)
    _append_render_event(engine,_current.get('job_id') or 'unknown','resource_wait',
                         'ready' if ready else ('cancelled' if cancel_event.is_set() else 'deferred'),
                         time.monotonic()-started,
                         None if ready or cancel_event.is_set() else mode.snapshot().get('deferred_reason'))
    return ready


def _defer_unavailable_task(task, engine, reason='recurso temporariamente indisponível'):
    kind, _, ident = task[:3]
    if kind in MANUAL_KINDS:
        changed = engine.exe('UPDATE marks SET status=?,note=? WHERE id=? AND status IN ("pending","rendering")',
                             ('pending', 'Aguardando recuperação da RAM física e da swap; marcação preservada', ident))
        if not changed:
            return False
    key=_task_key(task)
    with _condition:
        attempt=_retry_attempts.get(key,0)+1
        _retry_attempts[key]=attempt
        delay=min(RETRY_MAX_SECONDS,RETRY_BASE_SECONDS*(2**min(attempt-1,10)))
        _retry_at[key]=time.monotonic()+delay
        heapq.heappush(_heap, (0 if kind in MANUAL_KINDS else 5 if kind=='edit' else 20 if kind=='variant' else 10, next(_serial), task))
        _condition.notify_all()
    update_progress(1,f'Retentativa em até {round(delay)}s; candidato preservado')
    _append_render_event(engine,task[1],'retry','scheduled',reason=reason)
    return True


def _mark_transition(engine,mark_id,status,note,expected):
    states=tuple(expected)
    placeholders=','.join('?' for _ in states)
    return engine.exe('UPDATE marks SET status=?,note=? WHERE id=? AND status IN ('+placeholders+')',
                      (status,note,mark_id,*states))


def cancel_manual(task_id):
    # Only a manual mark in this render queue is cancelable; live jobs are untouched.
    engine=_engine
    if engine is None:return {'cancelled':False,'reason':'Motor de edição indisponível'}
    with _condition:
        current=(_current.get('kind') in MANUAL_KINDS and _current.get('task_id')==task_id)
        queued_index=next((i for i,entry in enumerate(_heap)
                           if entry[2][0] in MANUAL_KINDS and entry[2][2]==task_id),None)
        if not current and queued_index is None:
            from .manual_story_worker import enabled
            if enabled(engine.DATA) and _mark_transition(engine,task_id,'cancelled','Cancelado pelo usuário',('pending',)):
                return {'cancelled':True,'state':'cancelled'}
            return {'cancelled':False,'reason':'Esta marcação não está mais cancelável'}
        expected=('pending','rendering') if current else ('pending',)
        if not _mark_transition(engine,task_id,'cancelled','Cancelado pelo usuário',expected):
            return {'cancelled':False,'reason':'A marcação já terminou ou mudou de estado'}
        if current:
            event=_current.get('cancel_event')
            if event:event.set()
            _current['cancel_requested']=True
            _current['cancelable']=False
            return {'cancelled':True,'state':'cancelling'}
        entry=_heap.pop(queued_index)
        heapq.heapify(_heap)
        key=_task_key(entry[2]);_keys.discard(key);_retry_at.pop(key,None);_retry_attempts.pop(key,None)
        _condition.notify_all()
        return {'cancelled':True,'state':'cancelled'}

def update_progress(percent,note=''):
    with _guard:
        _current['progress']=max(0,min(100,int(percent)))
        if note:_current['note']=note

def active_edit_progress():
    with _guard:
        if _current.get('kind') not in ('edit','variant'):return {}
        return {'id':_active_task_id,'progress':_current.get('progress',0),'note':_current.get('note','')}


def manual_pending():
    with _guard:
        return any(task[2][0] in MANUAL_KINDS for task in _heap)

def variant_should_yield():
    with _guard:
        return any(task[2][0] in ('manual','edit','auto') and
                   _retry_at.get(_task_key(task[2]),0)<=time.monotonic() for task in _heap)


def _enqueue(priority,key,task,before_ready=None):
    if task[0]=='auto' and _engine is not None and getattr(_engine,'DATA',None) is not None:
        from publisher_local.export_registry import clip_deleted
        if clip_deleted(_engine.DATA,task[2]):return False
    with _condition:
        if key in _keys:return False
        _keys.add(key)
    try:
        # Reserve the ID, but do I/O outside the queue lock. Workers only
        # discover the candidate after its backlog and analysis source exist.
        if before_ready is not None:before_ready()
    except BaseException:
        with _condition:_keys.discard(key)
        raise
    with _condition:
        heapq.heappush(_heap,(priority,next(_serial),task))
        _condition.notify_all()
        return True

def _requeue_interrupted_auto(task):
    """Keep an automatic candidate after manual work preempts its encoder."""
    kind,jid,ident=task[:3]
    if kind!='auto':return False
    key=f'auto:{jid}:{ident}'
    with _condition:
        if any(item[2][0]=='auto' and item[2][1:3]==(jid,ident) for item in _heap):
            _keys.add(key)
            return True
        _keys.add(key)
        heapq.heappush(_heap,(10,next(_serial),task))
        _condition.notify_all()
    return True


def _release_idle_cache(engine, state, allow_current=False):
    if not state.get('enabled') or not (state.get('safe_optimization') or state.get('pressure') == 'high'):
        return False
    with _condition:
        idle = not _heap and (allow_current or _current['kind'] is None)
    if not idle or not engine.MODEL_CACHE:
        return False
    with engine.TRANSCRIBE_LOCK:
        engine.RESOURCE_MODE.release_idle_caches(engine.MODEL_CACHE.clear)
    return True


def enqueue_edit(engine,ident):
    row=engine.qry("SELECT * FROM clip_edits WHERE id=? AND state='pending'",(ident,),True)
    if not row:return False
    from .clip_reedit import EXTENSIONS, EditSourceUnavailable
    try:
        window=engine.edition_window(row['parent_id'],row['mode']) if row['mode'] in EXTENSIONS else engine.original_window(row['parent_id'])
        if not window:raise EditSourceUnavailable('Gravação original indisponível')
    except EditSourceUnavailable as exc:
        engine.exe("UPDATE clip_edits SET state='error',error=?,updated=? WHERE id=? AND state='pending'",(str(exc),time.time(),ident))
        return False
    m,files=window
    from .clip_variants import MODES, REQUESTED
    if row['mode'] in MODES:return False
    kind='variant' if row['mode'] in REQUESTED else 'edit'
    task=(kind,row['job_id'],ident,tuple(files),m['offset'],m['duration'],0)
    return _enqueue(20 if kind=='variant' else 5,_task_key(task),task)


def recover_edits(engine,boot=False):
    from .clip_variants import SQL_MODES
    if boot:
        engine.exe(f"UPDATE clip_edits SET state='cancelled',error='Variações agora são geradas sob pedido',updated=? WHERE state IN ('pending','rendering') AND mode IN {SQL_MODES}",(time.time(),))
        engine.exe("UPDATE clip_edits SET state='pending' WHERE state='rendering' AND attempts<3")
        engine.exe("UPDATE clip_edits SET state='error',error='Limite de recuperação atingido' WHERE state='rendering'")
    for row in engine.qry(f"SELECT id FROM clip_edits WHERE state='pending' AND mode NOT IN {SQL_MODES} ORDER BY created LIMIT 3"):
        enqueue_edit(engine,row['id'])


def fresh_source(item,now=None,limit=MAX_AUTO_SOURCE_AGE):
    """Use original capture time, not time of rendering or recovery."""
    now=time.time() if now is None else now
    try:
        captured=float(item.get('received_at') or Path(item['path']).stat().st_mtime)
        return 0<=now-captured<=limit
    except (OSError,ValueError,TypeError,KeyError):return False

def _story_resume_path(engine,jid):
    return engine.DATA/'sessions'/jid/'story-resume.json'

def _read_story_resume(engine,jid):
    try:
        d=json.loads(_story_resume_path(engine,jid).read_text(encoding='utf8'))
        end=float(d['end']);score=float(d['score'])
        if __import__('math').isfinite(end) and end>0 and 0<=score<=100:return ('story_resume',end,score)
    except (OSError,ValueError,TypeError,KeyError):pass
    return None

def _save_story_resume(engine,jid,marker):
    p=_story_resume_path(engine,jid)
    if marker is None:
        p.unlink(missing_ok=True);return
    p.parent.mkdir(parents=True,exist_ok=True)
    tmp=p.with_name('.story-resume-'+str(threading.get_ident())+'.tmp')
    try:
        tmp.write_text(json.dumps({'end':marker[1],'score':marker[2]},allow_nan=False),encoding='utf8')
        os.replace(tmp,p)
    finally:tmp.unlink(missing_ok=True)

def _single_story_enabled(engine,job_id):
    try:
        with (engine.DATA/'vps-single-story.enabled').open('r',encoding='ascii') as flag:
            raw=flag.read(129)
            values=raw.split()
    except (OSError,UnicodeError):return False
    import re
    return bool(len(raw)<=128 and 1<=len(values)<=3 and len(set(values))==len(values)
                and all(re.fullmatch(r'[a-f0-9]{32}',value) for value in values) and job_id in values)


def _recover_final_story(engine):
    # A live can end while the preceding part is still being rendered.
    # Drain only explicitly reserved continuations once the queue is free.
    with _guard:
        if _heap or _current['kind'] is not None:return
    from .capture_v26 import restore_timeline
    from .manual_story_worker import enabled
    if enabled(engine.DATA):
        manual=engine.qry("""SELECT DISTINCT j.id FROM jobs j JOIN marks m ON m.job_id=j.id
                               WHERE j.state IN ('DONE','STOPPED') AND m.status='pending'
                               ORDER BY m.created LIMIT 8""")
        manual=next((job for job in manual if not _single_story_enabled(engine,job['id'])),None)
        if manual:
            jid=manual['id']; job=engine.qry('SELECT * FROM jobs WHERE id=?',(jid,),True)
            parts=restore_timeline(engine.DATA/'sessions'/jid,engine,job)
            schedule(jid,parts,final=True)
            return
    for p in sorted((engine.DATA/'sessions').glob('*/story-resume.json')):
        jid=p.parent.name
        from .story_pending import deferred_ids
        if _single_story_enabled(engine,jid) or deferred_ids(p.parent):continue
        marker=_read_story_resume(engine,jid)
        if not marker:continue
        job=engine.qry('SELECT * FROM jobs WHERE id=?',(jid,),True)
        if not job:continue
        if job['state']=='STOPPED':
            _save_story_resume(engine,jid,None);continue
        if job['state']!='DONE':continue
        parts=restore_timeline(p.parent,engine,job)
        if not parts or not fresh_source(parts[-1],limit=MAX_STORY_TAIL_AGE):
            _save_story_resume(engine,jid,None);continue
        centers=set(range(len(parts)));centers.add(marker)
        schedule(jid,parts,centers,marker[1],final=True,allow_auto_with_manual=True)
        break

def _remote_index(engine):
    if _storage_hold:return None
    if not _current.get('kind') or not _current.get('job_id') or _remote_current or any(x[2][0]=='manual' for x in _heap):return None
    return next((i for i,x in enumerate(_heap) if x[2][0]=='auto' and x[2][5]<=300 and x[2][1]!=_current['job_id'] and _task_key(x[2]) not in _remote_attempted and _task_key(x[2]) not in _verified_auto_retries and any(item.get('id')==x[2][2] for item in (_read_auto_backlog(_backlog_path(engine,x[2][1])) or []))),None)

def _remote_worker():
    """Reserve a second automatic task for a different live, never a manual mark."""
    global _remote_available
    from . import remote_render
    next_receipt=0.
    while True:
        time.sleep(2)
        engine=_engine
        if engine is None:continue
        with _guard:busy=bool(_current.get('kind'))
        cfg=remote_render.client_config()
        if cfg and time.monotonic()>=next_receipt:
            next_receipt=time.monotonic()+30
            remote_render.flush_receipts(engine,cfg)
        _remote_available=bool(busy and cfg and remote_render.available(cfg))
        if not _remote_available:continue
        with _condition:
            index=_remote_index(engine)
            if index is None:continue
            entry=_heap.pop(index);heapq.heapify(_heap);task=entry[2];key=_task_key(task)
            _remote_attempted.add(key)
            _remote_current.update(kind='auto',job_id=task[1],task_id=task[2],progress=1,note='Preparando VPS',cancelable=False)
            _remote_available=False
        def progress(p,n):
            with _guard:_remote_current.update(progress=int(p),note=str(n)[:100])
        ok=False; skipped=False
        try:
            task=_compare_before_encoding(engine,task,progress)
            entry=(entry[0],entry[1],task)
            if not manual_pending():
                ok=remote_render.offload(engine,task,cfg,progress)
        except EditorialSkip as exc:
            skipped=True;_skip_editorial(engine,task,exc)
        except Exception:
            pass
        finally:
            with _condition:
                if skipped:
                    _keys.discard(key);_remote_attempted.discard(key)
                    _retry_at.pop(key,None);_retry_attempts.pop(key,None)
                elif ok:
                    _record_result(engine,task,'saved','Clipe salvo em Meus cortes')
                    _remove_auto_candidate(engine,task);_keys.discard(key);_remote_attempted.discard(key)
                    _retry_at.pop(key,None);_retry_attempts.pop(key,None)
                else:
                    from publisher_local.export_registry import clip_deleted
                    if clip_deleted(engine.DATA,task[2]):
                        _remove_auto_candidate(engine,task);_keys.discard(key);_remote_attempted.discard(key)
                    else:
                        # Same clip ID and source; local retry cannot duplicate a
                        # temporary VPS output which never enters its gallery.
                        heapq.heappush(_heap,entry)
                        _append_render_event(engine,task[1],'remote_render','fallback_local')
                        _record_result(engine,task,'waiting','VPS indisponível; corte devolvido à fila local')
                _remote_current.clear();_condition.notify_all()

def _resource_watchdog():
    while True:
        time.sleep(15)
        engine = _engine
        if engine is None:
            continue
        try:
            _release_idle_cache(engine, engine.RESOURCE_MODE.snapshot())
            recover_edits(engine)
            engine.cleanup_clip_edits()
            # Dedicated deferred candidates must recover independently of the old pilot flag.
            _recover_single_story(engine)
            _recover_final_story(engine)
            from .block_retention import prune_finished_sessions
            prune_finished_sessions(engine)
        except Exception:
            pass


def start(engine):
    global _started,_engine
    with _condition:
        _engine=engine
        if _started:return
        _started=True
        threading.Thread(target=_worker,name='cortalive-render-priority',
                         daemon=True).start()
        recover_all_auto_backlogs(engine)
        recover_edits(engine,boot=True)
        threading.Thread(target=_remote_worker,name='cortalive-remote-render',daemon=True).start()
        threading.Thread(target=_resource_watchdog,name='cortalive-memory-watchdog',
                         daemon=True).start()

def _enqueue_hybrid_source(engine,clip_id,job_id,files,offset,duration,score):
    # Existing hybrid protocol is capped at 300s; never submit a truncated proxy for a longer clip.
    if duration>300:return
    try:
        import os
        from pathlib import Path
        from publisher_local.queue_local import Queue
        from publisher_local.hybrid_sync_worker import enqueue_source_candidate
        home=Path(os.environ.get('CORTALIVE_PUBLISHER_HOME',str(Path.home()/'.cortalive-publisher-local')))
        source=Path(engine.DATA)
        from .clip_source import resolve_clip_source
        from .clip_series import source_position
        source_row=engine.qry('SELECT * FROM channel_streams WHERE job_id=? ORDER BY detected_at DESC LIMIT 1',(job_id,),True)
        parent=engine.qry('SELECT url,platform FROM jobs WHERE id=?',(job_id,),True)
        identity=resolve_clip_source(source_row,(parent or {}).get('url',''),(parent or {}).get('platform',''))
        position,connection=source_position(source/'sessions'/job_id,files,offset)
        q=Queue(home,source)
        try:
            enqueue_source_candidate(q,clip_id,files,offset,duration,{
            'title':'Destaque de áudio da transmissão','score':float(score),
            'duration':float(duration),'source_name':identity['source_name'],
            'source_platform':identity['source_platform'],'source_job_id':job_id,
            'sequence_start':position,'sequence_connection':connection,
            'media_consent':True,'capture_accepted':True,
            })
        finally:
            q.db.close()
    except Exception as exc:
        _append_render_event(engine,job_id,'hybrid_source','deferred',reason=type(exc).__name__)


def schedule(job_id,completed,centers=None,lastclip=-999.,final=False,allow_auto_with_manual=False,explicit_recovery=False):
    e=_engine
    if e is None:return lastclip
    from . import context_v27 as context
    segments=tuple(dict(x) for x in completed)
    total=sum(float(x['dur']) for x in segments)
    if _single_story_enabled(e,job_id):
        return _schedule_single_story(e,job_id,segments,centers,lastclip,final)
    from . import manual_story_worker as manual_story
    follow_story=manual_story.enabled(e.DATA)
    for m in e.qry('SELECT id,offset FROM marks WHERE job_id=? AND status="pending" ORDER BY created',(job_id,)):
        if follow_story:
            manual_story.schedule(e,job_id,m,segments,final,_enqueue)
            continue
        anchor=float(m['offset'])
        half=context.planned_half(anchor,total,segments,final=final)
        if half is None:continue
        plan=context.clip_slice(segments,anchor,total,half)
        if plan is None:
            if context.crosses_connection(segments,anchor,total,half):
                _mark_transition(e,m['id'],'error','Trecho incompleto: interrupção na captura',('pending',))
            continue
        files,offset,duration=plan
        if duration<45:
            if final:
                job=e.qry('SELECT state FROM jobs WHERE id=?',(job_id,),True)
                if job and job.get('state')=='DONE':
                    _mark_transition(e,m['id'],'error','Gravação encerrada sem 45s contínuos para esta marcação',('pending',))
            continue
        if not final and duration<89.5:continue
        if _enqueue(0,'manual:'+m['id'],('manual',job_id,m['id'],tuple(files),offset,duration,99)):
            _enqueue_hybrid_source(e,m['id'],job_id,files,offset,duration,99)
    # A requested mark always comes before automatic scoring/editing.
    if (not allow_auto_with_manual and
            e.qry('SELECT id FROM marks WHERE job_id=? AND status IN ("pending","rendering") LIMIT 1',(job_id,))):
        return lastclip
    if centers is None:return lastclip
    from .story_pending import deferred_ids
    if deferred_ids(e.DATA/'sessions'/job_id):
        for marker in list(centers):
            if isinstance(marker,tuple) and len(marker)==3 and marker[0]=='story_resume':centers.discard(marker)
        return lastclip
    # After a confirmed long story, do not admit a legacy candidate inside it.
    covered=e.qry("SELECT max(sequence_start+duration) AS covered FROM clips WHERE job_id=? AND sequence_start IS NOT NULL",(job_id,),True)
    if covered and covered['covered'] is not None:lastclip=max(lastclip,float(covered['covered']))
    with _guard:
        if sum(t[2][0]=='auto' for t in _heap)>=MAX_AUTO_PENDING:return lastclip
        if _remote_current.get('job_id')==job_id:return lastclip
        if _current['kind']=='auto' and (not _remote_available or _remote_current or _current.get('job_id')==job_id):return lastclip
    min_score=_minimum(e,job_id)
    cursor=0.;eligible=[]
    # lastclip is the previous reserved end, not the loudest instant.
    # Keep one contiguous continuation candidate per capture in memory.
    resumes=[v for v in centers if isinstance(v,tuple) and len(v)==3 and v[0]=='story_resume']
    if not resumes:
        saved=_read_story_resume(e,job_id)
        if saved:resumes=[saved];centers.add(saved)
    resume_at=resumes[0][1] if resumes else None
    if resume_at is not None and not context.score_at_least(resumes[0][2],min_score):
        centers.discard(resumes[0]);_save_story_resume(e,job_id,None)
        resumes=[];resume_at=None
    if resume_at is not None and not explicit_recovery:
        # A reserved tail is useful only while it is recent. Do not process
        # hours-old footage simply because a renderer has become free.
        current=next((seg for seg in reversed(segments) if Path(seg['path']).is_file()),None)
        if current is None or total-resume_at>MAX_STORY_TAIL_AGE or not fresh_source(current,limit=MAX_STORY_TAIL_AGE):
            centers.discard(resumes[0]);_save_story_resume(e,job_id,None)
            resumes=[];resume_at=None
    if resume_at is not None:
        # Only continue within the original connection. Do not bridge a gap.
        before=context.segment_at(segments,resume_at-.01)
        after=context.segment_at(segments,resume_at+.01)
        if after is None and total<=resume_at+.01:
            if not final:return lastclip
        if before and after and before[0].parent==after[0].parent:
            plan=context.plan_story(segments,resume_at,total,final,previous_end=resume_at,resume=True)
            if plan:
                files,offset,duration,left,right,more=plan
                ident=hashlib.sha256(f'{job_id}:story:{left:.3f}'.encode()).hexdigest()[:32]
                # Admission inherits the originally accepted moment, not a fake higher score.
                origin_score=resumes[0][2]
                task=('auto',job_id,ident,tuple(files),offset,duration,origin_score)
                eligible.append((left,None,task,right,more))
            elif not final:return lastclip
            else:
                centers.discard(resumes[0]);_save_story_resume(e,job_id,None)
        else:
            centers.discard(resumes[0]);_save_story_resume(e,job_id,None)
    if not eligible and (not final or explicit_recovery):
        for i,item in enumerate(segments):
            anchor=cursor+float(item['dur'])/2
            cursor+=float(item['dur'])
            if i in centers or not context.score_at_least(item.get('score'),min_score) or anchor<15 or anchor<lastclip+10:continue
            if not Path(item['path']).is_file():continue
            if not explicit_recovery and (total-anchor>MAX_AUTO_SOURCE_AGE or not fresh_source(item)):continue
            if len(eligible)>=5:break
            plan=context.plan_story(segments,anchor,total,final,previous_end=max(0.,lastclip),editorial=True)
            if plan is None:
                # An unresolved earlier story cannot be skipped merely because
                # a later moment has a louder score or a pause.
                if not final and not eligible:return lastclip
                break
            files,offset,duration,left,right,more=plan
            ident=hashlib.sha256(f'{job_id}:{i}'.encode()).hexdigest()[:32]
            task=('auto',job_id,ident,tuple(files),offset,duration,float(item['score']))
            eligible.append((anchor,i,task,right,more))
    if eligible:
        priority=getattr(e,'rated_candidate_priority',None)
        # Rank ready candidates by measured score and feedback, but preserve
        # the earliest contiguous story: only compare candidates inside its window.
        first=eligible[0]; earliest_end=first[3]
        comparable=[x for x in eligible if x[0]<earliest_end and
                    (x[1] is None or x[0]-first[0]<=60)]
        def rank(candidate):
            anchor,index,task,right,_=candidate
            if index is None:return (-task[-1],anchor)
            feedback=priority(job_id,task[-1]) if priority else 0.
            return (-context.rank_moment(segments,index,task[-1],right-task[-2],right,feedback),anchor)
        ranked=sorted(comparable,key=rank)
        if first[4]:ranked=[first] # preserve continuation checkpoint
        for anchor,i,task,right,more in ranked:
            _,_,ident,files,offset,duration,score=task
            if task!=first[2]:
                # The strongest block must actually be in the queued video.
                # Keep the earliest introduction and extend only as needed to
                # preserve the selected block's own ending.
                left=first[3]-first[2][-2]
                candidate_right=max(first[3],right)
                if candidate_right-left>context.MAX_STORY_SECONDS or more:
                    continue
                if candidate_right<=first[3]+.001:
                    files,offset,duration=first[2][3:6]
                else:
                    combined=context.story_slice(segments,left,candidate_right)
                    if combined is None:continue
                    files,offset,duration=combined
                ident=first[2][2]
                right=candidate_right
                task=('auto',job_id,ident,tuple(files),offset,duration,score)
                i=first[1]
            options=[]
            if not more and not resumes and not final and not explicit_recovery and len(eligible)>1:
                from .moment_preview import points
                options=[{'task':task,'samples':points(segments,right-duration,right,anchor),'prior':score}]
                for aa,ii,tt,rr,tail in sorted(eligible,key=rank):
                    if ii is None or tail or aa>=first[0]+100 or rr>right+35:continue
                    other_left=rr-tt[-2]
                    if other_left<right:
                        # For the same story keep its original opening. Preview
                        # the exact alternate window that would be rendered.
                        if rr<=right+.1:continue
                        edge=right-duration
                        if rr-edge>context.MAX_STORY_SECONDS:continue
                        view=context.story_slice(segments,edge,rr)
                        if view is None:continue
                        ff,oo,dd=view
                    else:
                        edge=other_left
                        ff,oo,dd=tt[3:6]
                    alt=('auto',job_id,ident,tuple(ff),oo,dd,tt[-1])
                    if any(other['task'][3:6]==alt[3:6] for other in options):continue
                    samples=points(segments,edge,rr,aa)
                    if not samples:continue
                    options.append({'task':alt,'samples':samples,'prior':tt[-1],'end':rr})
                    if len(options)>=3:break
            def prepare():
                _persist_auto_candidate(e,task,'queued')
                if len(options)>1:
                    with _guard:_preview_options[_task_key(task)]=options
                else:
                    _enqueue_hybrid_source(e,ident,job_id,files,offset,duration,score)
            if _enqueue(10,f'auto:{job_id}:{ident}',task,before_ready=prepare):
                if i is not None:centers.add(i)
                for marker in resumes:centers.discard(marker)
                marker=('story_resume',right,score) if more else None
                if marker:centers.add(marker)
                try:_save_story_resume(e,job_id,marker)
                except OSError:_append_render_event(e,job_id,'story','checkpoint_failed')
                return max([right]+[x.get('end',right) for x in options])
    return lastclip

def _recover_single_story(engine):
    # Only known checkpoint work; a restart never scans old lives for new stories.
    import re
    from . import story_live,story_cursor
    from .capture_v26 import restore_timeline
    jobs=engine.qry("SELECT * FROM jobs WHERE platform<>'hybrid' AND state IN ('CAPTURING','DONE','STOPPED') ORDER BY updated DESC LIMIT 12")
    for job in jobs:
        jid=job['id']; folder=engine.DATA/'sessions'/jid
        from .story_pending import deferred_ids
        enabled=_single_story_enabled(engine,jid);deferred=deferred_ids(folder)
        if not enabled and not deferred:continue
        files=sorted(p for p in folder.glob('single-*.json') if re.fullmatch(r'single-(?:story(?:-[0-9a-f]{32})?|auto-[0-9a-f]{32})[.]json',p.name))
        if not files:continue
        try:segments=restore_timeline(folder,engine,job)
        except (OSError,ValueError,KeyError):continue
        if not segments:continue
        for path in files[:12]:
            try:state=story_cursor.load(path)
            except (OSError,ValueError,KeyError):continue
            if not enabled and (state.clip_id not in deferred or path.name!='single-auto-'+state.clip_id+'.json'):continue
            manual=path.name.startswith('single-story-')
            if manual:
                m=engine.qry('SELECT status FROM marks WHERE id=? AND job_id=?',(state.clip_id,jid),True)
                if not m or m['status']!='pending':continue
            task=('storymanual' if manual else 'storyauto',jid,state.clip_id,(),state.left,0.,state.score)
            _enqueue(0 if manual else 10,_task_key(task),task)


def _schedule_single_story(e,jid,segments,centers,lastclip,final):
    from . import story_live
    if not segments:return lastclip
    marks=e.qry('SELECT id,offset FROM marks WHERE job_id=? AND status="pending" ORDER BY created LIMIT 8',(jid,))
    for m in marks:
        st=story_live.admit_manual(e,jid,segments,m['id'],float(m['offset']))
        if st is None:continue
        task=('storymanual',jid,st.clip_id,(),st.left,0.,st.score)
        _enqueue(0,_task_key(task),task)
    if centers is None or marks:return lastclip
    covered=e.qry("SELECT max(sequence_start+duration) AS covered FROM clips WHERE job_id=? AND sequence_start IS NOT NULL",(jid,),True)
    if covered and covered['covered'] is not None:lastclip=max(lastclip,float(covered['covered']))
    minimum=_minimum(e,jid)
    active=story_live.active_auto(e,jid)
    if not active:
        story_live.admit_auto(e,jid,segments,lastclip=lastclip,minimum=minimum)
    elif not final:
        story_live.admit_parallel(e,jid,segments,lastclip=lastclip,minimum=minimum)
    for _,st in story_live.active_auto(e,jid):
        task=('storyauto',jid,st.clip_id,(),st.left,0.,st.score)
        _enqueue(10,_task_key(task),task)
    return lastclip


def _run_single_step(e,task,cancel_event):
    from . import story_live
    from .capture_v26 import restore_timeline
    kind,jid,ident=task[:3]
    manual=kind=='storymanual'
    folder=e.DATA/'sessions'/jid
    job=e.qry('SELECT * FROM jobs WHERE id=?',(jid,),True)
    if not job:return None
    if manual and not _mark_transition(e,ident,'rendering','Aguardando o desfecho da história',('pending',)):
        return None
    try:
        segments=restore_timeline(folder,e,job)
        state=story_live.step(e,jid,segments,manual=manual,mark_id=ident if manual else None,
                              cancel_event=cancel_event,closed=job['state'] in ('DONE','STOPPED'),expected_clip=ident)
        from .story_pending import deferred_ids
        held=ident in deferred_ids(folder)
        if state.status=='capped' and not manual:
            _save_story_resume(e,jid,('story_resume',state.end,task[-1]))
            _append_render_event(e,jid,'story_boundary','safety_limit',reason=f'{MAX_STORY_SECONDS}s; continuação reservada, sem afirmar desfecho')
        if state.status in ('saved','capped','interrupted','incomplete','deleted','overlap') or (held and state.status=='source_missing'):
            story_live.close_checkpoint(e,jid,ident,manual=manual,reason='saved' if state.status=='capped' else 'incomplete' if state.status=='source_missing' else state.status)
            if held:
                (folder/('story-deferred-'+ident+'.json')).unlink(missing_ok=True)
                if state.status not in ('saved','capped'):_record_result(e,task,'waiting','História sem desfecho confirmado; original preservado')
        if manual and state.status in ('saved','capped'):
            e.exe('UPDATE marks SET status="done",clip_id=?,note=? WHERE id=? AND status="rendering"',(state.clip_id,'História concluída',ident))
        elif manual and state.status in ('interrupted','incomplete','source_missing','deleted'):
            _mark_transition(e,ident,'error','História sem desfecho confirmado; gravação preservada',('rendering',))
        if state.status in ('saved','capped'):
            _record_result(e,task,'saved','Limite de 8 minutos; clipe salvo' if state.status=='capped' else 'História completa salva em Meus cortes')
            return state.clip_id
        return None
    finally:
        if manual:
            _mark_transition(e,ident,'pending','Aguardando o desfecho da história',('rendering',))


def _pop_ready_task():
    global _storage_starting
    with _condition:
        while True:
            if _storage_hold or not _heap:
                _condition.wait()
                continue
            now=time.monotonic()
            ready=[(entry[0],entry[1],index) for index,entry in enumerate(_heap)
                   if _retry_at.get(_task_key(entry[2]),0.0)<=now]
            if ready:
                _,_,index=min(ready)
                _,_,task=_heap.pop(index)
                heapq.heapify(_heap)
                _storage_starting=True
                return task
            delay=min(_retry_at.get(_task_key(entry[2]),now)-now for entry in _heap)
            _condition.wait(max(0.01,delay))


def _minimum(engine,job_id):
    return engine.job_min_score(job_id) if hasattr(engine,'job_min_score') else getattr(engine,'MIN_AUTO_SCORE',0)


def _apply_story_review(engine,task,progress):
    from .story_end_review import review_task
    if task[0]!='auto' or _task_key(task) in _verified_auto_retries:return task
    choice=review_task(engine,task,progress,manual_pending)
    if not choice:return task
    end,reason=choice
    if not 27<=end<=task[5]-12:return task
    edited=(*task[:5],end,task[-1])
    if not _persist_auto_candidate(engine,edited,reason,refresh_identity=True):return task
    _append_render_event(engine,task[1],'story_end','confirmed',reason=f'{task[5]:.1f}s -> {end:.1f}s; {reason}')
    return edited


def _compare_before_encoding(engine,task,progress):
    key=_task_key(task)
    with _guard:options=_preview_options.pop(key,None)
    if not options:
        reviewed=_apply_story_review(engine,task,progress)
        if reviewed!=task:_enqueue_hybrid_source(engine,reviewed[2],reviewed[1],*reviewed[3:])
        return reviewed
    jid=task[1];minimum=_minimum(engine,jid)
    options=[x for x in options if x['task'][-1]>=minimum]
    if not options:raise EditorialSkip('Nenhuma prévia atingiu a nota mínima atual.')
    primary=options[0]['task'];chosen=primary
    if len(options)>1 and not manual_pending() and _preview_lock.acquire(blocking=False):
        try:
            from .moment_preview import choose
            with heavy_work_slot(engine.DATA/'heavy-work.lock',blocking=False,min_available_kb=700*1024):
                progress(3,f'Comparando {len(options)} prévias antes de editar')
                best,ranks,spoken=choose(options,engine.DATA,stop=manual_pending)
                if ranks:
                    chosen=options[best]['task']
                    _append_render_event(engine,jid,'preview_review','selected',
                        reason=f'{len(ranks)} prévias; escolha {best+1}; '+
                               ('imagem e fala local' if spoken else 'imagem e áudio local'))
        except (WorkUnavailable,OSError,ValueError,IndexError,TypeError):
            chosen=primary
        finally:_preview_lock.release()
    if chosen!=task:
        # Variant paths were built from the same validated capture timeline.
        # Update the retry proof to match only those retained local originals.
        if not _persist_auto_candidate(engine,chosen,'prévia selecionada',refresh_identity=True):
            chosen=task
    if chosen[-1]<_minimum(engine,jid):
        raise EditorialSkip('Nota do trecho abaixo do mínimo atual.')
    chosen=_apply_story_review(engine,chosen,progress)
    _enqueue_hybrid_source(engine,chosen[2],jid,*chosen[3:])
    return chosen


def _skip_editorial(engine,task,exc):
    _remove_auto_candidate(engine,task)
    _append_render_event(engine,task[1],'editorial','skipped',reason=str(exc))
    _record_result(engine,task,'skipped',str(exc))


def _worker():
    global _current,_active_task_id,_storage_starting
    while True:
        task=_pop_ready_task()
        kind,jid,ident,files,offset,duration,score=task
        cancel_event=threading.Event()
        with _condition:
            _active_task_id=ident
            _storage_starting=False
            _current={'kind':kind,'task_id':ident if kind in STORY_KINDS or kind in MANUAL_KINDS else None,
                      'job_id':jid,'progress':0,
                      'note':'Preparando marcação' if kind=='manual' else 'Gerando variação solicitada' if kind=='variant' else 'Refazendo enquadramento' if kind=='edit' else 'Preparando corte automático',
                      'cancelable':kind in MANUAL_KINDS,'cancel_requested':False,
                      'cancel_event':cancel_event}
        e=_engine
        requeued=False
        result=None
        try:
            if not _wait_for_resources(e,cancel_event):
                if kind=='manual' and cancel_event.is_set():
                    _mark_transition(e,ident,'cancelled','Cancelado pelo usuário',('pending','rendering'))
                elif not cancel_event.is_set():
                    raise WorkUnavailable('Tempo limite aguardando recursos; tarefa preservada para nova tentativa.')
                continue
            if kind in STORY_KINDS:
                result=_run_single_step(e,task,cancel_event)
                continue
            if kind in ('edit','variant'):
                row=e.qry("SELECT * FROM clip_edits WHERE id=? AND state='pending'",(ident,),True)
                if not row:continue
                if kind=='variant' and variant_should_yield():
                    requeued=_defer_unavailable_task(task,e,'corte principal ou edição manual aguardando prioridade')
                    continue
                from .clip_reedit import EXTENSIONS, EditSourceUnavailable
                window=e.edition_window(row['parent_id'],row['mode']) if row['mode'] in EXTENSIONS else e.original_window(row['parent_id'])
                if not window:raise EditSourceUnavailable('Gravação original indisponível')
                parent=e.qry('SELECT score FROM clips WHERE id=?',(row['parent_id'],),True)
                if not parent:raise ValueError('Clipe original removido')
                if not e.exe("UPDATE clip_edits SET state='rendering',attempts=attempts+1,updated=? WHERE id=? AND state='pending'",(time.time(),ident)):continue
                manifest,original=window
                outcome={}
                variant_kw={'variant_manifest':manifest,'output_window':outcome} if kind=='variant' else {}
                try:
                    result=e.render_clip(jid,original,parent['score'],offset=manifest['offset'],seconds=manifest['duration'],priority=kind,clip_id=ident,edit_parent=row['parent_id'],edit_mode=row['mode'],**variant_kw)
                except WorkUnavailable:
                    if kind=='variant':
                        e.exe("UPDATE clip_edits SET attempts=max(0,attempts-1) WHERE id=? AND state='rendering'",(ident,))
                    raise
                if not result and kind=='variant' and (outcome.get('variant_interrupted') or variant_should_yield()):
                    e.exe("UPDATE clip_edits SET state='pending',attempts=max(0,attempts-1),updated=? WHERE id=? AND state='rendering'",(time.time(),ident))
                    requeued=_defer_unavailable_task(task,e,'variação solicitada cedendo prioridade ao corte principal ou à edição manual')
                    continue
                if not result:raise RuntimeError('Edição interrompida')
                continue
            if kind=='auto' and manual_pending():
                requeued=_defer_unavailable_task(task,e,'marcação manual aguardando prioridade')
                continue
            if kind=='manual':
                if not _mark_transition(e,ident,'rendering','Preparando vídeo',('pending',)):
                    continue
            else:
                # Do not take time away from a new manual mark.
                if e.qry('SELECT id FROM marks WHERE job_id=? AND status IN ("pending","rendering") LIMIT 1',(jid,)):
                    requeued=_defer_unavailable_task(task,e,'aguardando marcação manual prioritária')
                    continue
            if kind=='auto':
                from .story_pending import deferred_ids
                if deferred_ids(e.DATA/'sessions'/jid):
                    requeued=_defer_unavailable_task(task,e,'História anterior em análise, fonte preservada')
                    continue
                task=_compare_before_encoding(e,task,update_progress)
                kind,jid,ident,files,offset,duration,score=task
                if manual_pending():
                    requeued=_defer_unavailable_task(task,e,'marcação manual aguardando prioridade')
                    continue
            from publisher_local.export_registry import clip_deleted
            if kind=='auto' and _task_key(task) in _verified_auto_retries:
                # Retention or a file replacement may happen while a retry waits.
                if auto_retry_candidate(e,jid,ident)!=task:
                    _record_result(e,task,'failed','A gravação original mudou enquanto aguardava.')
                    continue
            if kind=='auto' and clip_deleted(e.DATA,ident):
                _remove_auto_candidate(e,task)
                continue
            existing=e.qry('SELECT id FROM clips WHERE id=?',(ident,),True)
            if kind=='auto' and not existing and _task_key(task) not in _verified_auto_retries and score<_minimum(e,jid):
                raise EditorialSkip('Nota do trecho abaixo do mínimo atual.')
            extension={}
            from . import manual_story_worker as manual_story
            durable=False
            if kind=='manual' and manual_story.enabled(e.DATA):
                rec=e.qry('SELECT root_id,part,end_state,end_at,start FROM manual_story_work WHERE mark_id=?',(ident,),True)
                durable=bool(rec)
                if rec and not existing:
                    reviewed=manual_story.review(e,jid,ident,cancel_event,update_progress)
                    if not reviewed:continue
                    files,offset,duration,part,end_state=reviewed
                    original=e.qry('SELECT title FROM clips WHERE id=? AND job_id=?',(rec['root_id'],jid),True) if part>1 else None
                    extension={'manual_story_meta':((original or {}).get('title'),part,end_state),
                               'semantic_override':[]}
                elif rec and rec['end_state'] and rec['end_at'] is not None:
                    duration=round(rec['end_at']-rec['start'],3)
            auto_outcome={}
            if kind=='auto':extension['output_window']=auto_outcome
            result=ident if existing else e.render_clip(jid,list(files),score,offset=offset,seconds=duration,
                                 manual=(kind=='manual'),priority=kind,
                                 cancel_event=cancel_event if kind=='manual' else None,
                                 clip_id=ident,**extension)
            if result:
                _record_result(e,task,'saved','Clipe salvo em Meus cortes')
            if kind=='auto' and result is None and auto_outcome.get('deferred_story'):
                # Durable special checkpoint owns the source and is recovered
                # by the story watchdog. Do not requeue the arbitrary 300s cut.
                _remove_auto_candidate(e,task)
                _save_story_resume(e,jid,None)
                _record_result(e,task,'waiting','História continua; aguardando desfecho confirmado')
                continue
            if kind=='auto' and result is None:
                # A queued manual mark may preempt the encoder. Keep the task and its files.
                requeued=_requeue_interrupted_auto(task)
            elif kind=='auto' and result:
                _remove_auto_candidate(e,task)
            if kind=='manual':
                if cancel_event.is_set():
                    _mark_transition(e,ident,'cancelled','Cancelado pelo usuário',('rendering',))
                elif result:
                    if durable:
                        if not manual_story.finish(e,jid,ident,result,duration):
                            requeued=_defer_unavailable_task(task,e,'Não foi possível confirmar gravação e continuação')
                            continue
                    else:
                        e.exe('UPDATE marks SET status="done",clip_id=?,note=? WHERE id=? AND status="rendering"',
                              (result,f'Clipe salvo ({round(duration)}s)',ident))
                else:
                    e.exe('UPDATE marks SET status="pending",note=? WHERE id=? AND status="rendering"',
                          ('A edição foi interrompida; será tentada novamente',ident))
        except EditorialSkip as exc:
            _skip_editorial(e,task,exc)
        except WorkUnavailable as exc:
            if kind in ('edit','variant'):
                e.exe("UPDATE clip_edits SET state='pending',updated=? WHERE id=? AND state='rendering'",(time.time(),ident))
                requeued=_defer_unavailable_task(task,e,str(exc))
            elif kind == 'manual' and cancel_event.is_set():
                _mark_transition(e, ident, 'cancelled', 'Cancelado pelo usuário', ('pending', 'rendering'))
            else:
                requeued = _defer_unavailable_task(task, e, str(exc))
        except Exception as exc:
            message=(str(exc).splitlines()[-1] if str(exc) else type(exc).__name__)[:200]
            phase=_current.get('note') or 'render'
            _append_render_event(e,jid,'render','error',reason=f'{phase}: {message}')
            # Retry transient encoder/IO failures once, using the same clip ID.
            transient=isinstance(exc,(__import__('subprocess').TimeoutExpired,TimeoutError,BlockingIOError)) or 'tempo limite' in message.lower()
            already_saved=e.qry('SELECT id FROM clips WHERE id=?',(ident,),True)
            if kind in ('edit','variant'):
                row=e.qry('SELECT attempts FROM clip_edits WHERE id=?',(ident,),True)
                retry=transient and row and row['attempts']<3
                from .clip_reedit import EditSourceUnavailable
                reason='Edição será retomada' if retry else (message if isinstance(exc,EditSourceUnavailable) else 'Não foi possível gerar a versão alternativa')
                e.exe("UPDATE clip_edits SET state=?,error=?,updated=? WHERE id=? AND state IN ('pending','rendering')",('pending' if retry else 'error',reason,time.time(),ident))
                if retry:requeued=_defer_unavailable_task(task,e,message)
            elif transient and not already_saved and _retry_attempts.get(_task_key(task),0)<1 and not cancel_event.is_set():
                requeued=_defer_unavailable_task(task,e,message)
            elif kind=='manual' and not cancel_event.is_set():
                e.exe('UPDATE marks SET status="error",note=? WHERE id=? AND status="rendering"',(message,ident))
            elif kind=='auto':
                _persist_auto_candidate(e,task,message)
            if kind not in ('edit','variant') and not already_saved:
                friendly='Tela preta detectada; clipe não salvo.' if 'BLACK_SCREEN' in message or 'BLACK_PANEL' in message else 'Falha na exportação ou validação; clipe não salvo.'
                _record_result(e,task,'waiting' if requeued else 'failed','Nova tentativa na fila' if requeued else friendly)
            try:
                folder=e.DATA/'sessions'/jid
                folder.mkdir(parents=True,exist_ok=True)
                with (folder/'render.log').open('a',encoding='utf-8') as out:
                    out.write(f'{kind}:{ident}: {message}\n')
            except OSError:pass
        finally:
            try:
                _release_idle_cache(e, e.RESOURCE_MODE.snapshot(), allow_current=True)
            except Exception:
                pass
            with _condition:
                if not requeued:
                    key=_task_key(task)
                    _keys.discard(key)
                    _retry_at.pop(key,None)
                    _retry_attempts.pop(key,None)
                    _remote_attempted.discard(key)
                    _verified_auto_retries.discard(key)
                    _preview_options.pop(key,None)
                _active_task_id=None
                _current={'kind':None,'task_id':None,'job_id':None,'progress':0,'note':'',
                          'cancelable':False,'cancel_requested':False,'cancel_event':None}
            if result and kind in ('auto','manual'):
                from .retire_after_save import after_render
                after_render(e,jid)

def recover(job_id,include_errors=False,include_auto=False):
    """Find recordings preserved on disk and requeue manually marked moments.
    Does not restart or modify the original livestream capture.
    """
    e=_engine
    if e is None:return {'scheduled':0,'reason':'renderer not started'}
    folder=e.DATA/'sessions'/job_id
    if not folder.is_dir():return {'scheduled':0,'reason':'no saved capture'}
    from .capture_v26 import restore_timeline
    job=e.qry('SELECT * FROM jobs WHERE id=?',(job_id,),True) or {}
    parts=restore_timeline(folder,e,job)
    if not any(Path(p['path']).is_file() for p in parts):
        return {'scheduled':0,'reason':'no readable segment'}
    if include_errors:
        e.exe('UPDATE marks SET status="pending",note="Tentativa de recuperação" WHERE job_id=? AND status="error"',
              (job_id,))
    before=snapshot()['queued']
    schedule(job_id,parts,final=True)
    auto_recovered=recover_auto_backlog(e,job_id,explicit=include_auto)
    if include_auto and not e.qry('SELECT id FROM clips WHERE job_id=? LIMIT 1',(job_id,)):
        queued=any(item['kind']=='auto' and item['job_id']==job_id for item in snapshot()['tasks'])
        if not queued:
            before_auto=sum(item['kind']=='auto' and item['job_id']==job_id for item in snapshot()['tasks'])
            schedule(job_id,parts,centers=set(),lastclip=-999.,final=True,allow_auto_with_manual=True,explicit_recovery=True)
            after_auto=sum(item['kind']=='auto' and item['job_id']==job_id for item in snapshot()['tasks'])
            auto_recovered+=max(0,after_auto-before_auto)
    return {'scheduled':max(0,snapshot()['queued']-before),'auto_recovered':auto_recovered,'segments':len(parts),
            'available_seconds':round(sum(p['dur'] for p in parts),1)}
