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
from .heavy_work import WorkUnavailable

_guard=threading.RLock()
_condition=threading.Condition(_guard)
_heap=[]
_keys=set()
_serial=itertools.count()
_started=False
_engine=None
_current={'kind':None,'task_id':None,'job_id':None,'progress':0,'note':'','cancelable':False,'cancel_requested':False,'cancel_event':None}
_remote_current={}
_last_result={}
_last_result_kind=None
_active_task_id=None
_remote_available=False
_remote_attempted=set()
_verified_auto_retries=set()
MAX_AUTO_PENDING=1
MAX_AUTO_SOURCE_AGE=420
MAX_STORY_TAIL_AGE=600
RESOURCE_WAIT_SECONDS=20.0
RETRY_BASE_SECONDS=2.0
RETRY_MAX_SECONDS=60.0
_retry_attempts={}
_retry_at={}

def snapshot():
    with _guard:
        current={k:v for k,v in _current.items() if k!='cancel_event'}
        tasks=[{'kind':task[0], 'task_id':task[2] if task[0]=='manual' else None,
                'job_id':task[1], 'cancelable':task[0]=='manual'}
               for _,_,task in sorted(_heap)]
        return {'current':current,'remote':dict(_remote_current),'last_result':dict(_last_result),'queued':len(_heap),
                'manual_queued':sum(t[2][0]=='manual' for t in _heap),
                'tasks':tasks}


def diagnostic_queue():
    """Internal read-only snapshot separate from the updater's status contract."""
    with _guard:
        active=[]
        if _current.get('kind'):
            active.append((dict(kind=_current['kind'],task_id=_active_task_id,job_id=_current['job_id'],
                                note=_current['note'],progress=_current['progress']),True))
        if _remote_current:
            active.append(({k:_remote_current.get(k) for k in ('kind','task_id','job_id','note','progress')},True))
        queued=[(dict(kind=t[0],task_id=t[2],job_id=t[1]),False) for _,_,t in sorted(_heap)[:24]]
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
    return f'{kind}:{ident}' if kind in ('manual','edit') else f'auto:{jid}:{ident}'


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
        if not all(map(math.isfinite,(offset,duration,score))) or not (offset>=0 and 2<=duration<=300 and 0<=score<=100):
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


def _persist_auto_candidate(engine, task, reason):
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
    if kind == 'manual':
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
        heapq.heappush(_heap, (0 if kind == 'manual' else 5 if kind=='edit' else 10, next(_serial), task))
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
        current=(_current.get('kind')=='manual' and _current.get('task_id')==task_id)
        queued_index=next((i for i,entry in enumerate(_heap)
                           if entry[2][0]=='manual' and entry[2][2]==task_id),None)
        if not current and queued_index is None:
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

def manual_pending():
    with _guard:
        return any(task[2][0]=='manual' for task in _heap)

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
    return _enqueue(5,'edit:'+ident,('edit',row['job_id'],ident,tuple(files),m['offset'],m['duration'],0))


def recover_edits(engine,boot=False):
    if boot:engine.exe("UPDATE clip_edits SET state='pending' WHERE state='rendering' AND attempts<3")
    if boot:engine.exe("UPDATE clip_edits SET state='error',error='Limite de recuperação atingido' WHERE state='rendering'")
    for row in engine.qry("SELECT id FROM clip_edits WHERE state='pending' ORDER BY created LIMIT 3"):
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

def _recover_final_story(engine):
    # A live can end while the preceding part is still being rendered.
    # Drain only explicitly reserved continuations once the queue is free.
    with _guard:
        if _heap or _current['kind'] is not None:return
    from .capture_v26 import restore_timeline
    for p in sorted((engine.DATA/'sessions').glob('*/story-resume.json')):
        jid=p.parent.name;marker=_read_story_resume(engine,jid)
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
    if not _current.get('kind') or not _current.get('job_id') or _remote_current or any(x[2][0]=='manual' for x in _heap):return None
    return next((i for i,x in enumerate(_heap) if x[2][0]=='auto' and x[2][1]!=_current['job_id'] and _task_key(x[2]) not in _remote_attempted and _task_key(x[2]) not in _verified_auto_retries and any(item.get('id')==x[2][2] for item in (_read_auto_backlog(_backlog_path(engine,x[2][1])) or []))),None)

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
        ok=False
        try:
            ok=remote_render.offload(engine,task,cfg,progress)
        except Exception:
            pass
        finally:
            with _condition:
                if ok:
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
            _recover_final_story(engine)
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
    for m in e.qry('SELECT id,offset FROM marks WHERE job_id=? AND status="pending" ORDER BY created',(job_id,)):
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
    with _guard:
        if sum(t[2][0]=='auto' for t in _heap)>=MAX_AUTO_PENDING:return lastclip
        if _remote_current.get('job_id')==job_id:return lastclip
        if _current['kind']=='auto' and (not _remote_available or _remote_current or _current.get('job_id')==job_id):return lastclip
    min_score=e.job_min_score(job_id) if hasattr(e,'job_min_score') else e.MIN_AUTO_SCORE
    cursor=0.;eligible=[]
    # lastclip is the previous reserved end, not the loudest instant.
    # Keep one contiguous continuation candidate per capture in memory.
    resumes=[v for v in centers if isinstance(v,tuple) and len(v)==3 and v[0]=='story_resume']
    if not resumes:
        saved=_read_story_resume(e,job_id)
        if saved:resumes=[saved];centers.add(saved)
    resume_at=resumes[0][1] if resumes else None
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
            if i in centers or item['score']<min_score or anchor<15 or anchor<lastclip+10:continue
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
        ranked=sorted(comparable,key=lambda x:(-(x[2][-1]+5*(priority(job_id,x[2][-1]) if priority and x[1] is not None else 0)),x[0]))
        if first[4]:ranked=[first] # preserve continuation checkpoint
        for anchor,i,task,right,more in ranked:
            _,_,ident,files,offset,duration,score=task
            if task!=first[2]:
                # Better evidence within the same story must not discard its beginning.
                _,_,ident,files,offset,duration,_=first[2]
                task=('auto',job_id,ident,files,offset,duration,score)
                anchor,i,_,right,more=first
            def prepare():
                _persist_auto_candidate(e,task,'queued')
                _enqueue_hybrid_source(e,ident,job_id,files,offset,duration,score)
            if _enqueue(10,f'auto:{job_id}:{ident}',task,before_ready=prepare):
                if i is not None:centers.add(i)
                for marker in resumes:centers.discard(marker)
                marker=('story_resume',right,score) if more else None
                if marker:centers.add(marker)
                try:_save_story_resume(e,job_id,marker)
                except OSError:_append_render_event(e,job_id,'story','checkpoint_failed')
                return right
    return lastclip

def _pop_ready_task():
    with _condition:
        while True:
            if not _heap:
                _condition.wait()
                continue
            now=time.monotonic()
            ready=[(entry[0],entry[1],index) for index,entry in enumerate(_heap)
                   if _retry_at.get(_task_key(entry[2]),0.0)<=now]
            if ready:
                _,_,index=min(ready)
                _,_,task=_heap.pop(index)
                heapq.heapify(_heap)
                return task
            delay=min(_retry_at.get(_task_key(entry[2]),now)-now for entry in _heap)
            _condition.wait(max(0.01,delay))


def _worker():
    global _current,_active_task_id
    while True:
        task=_pop_ready_task()
        kind,jid,ident,files,offset,duration,score=task
        cancel_event=threading.Event()
        with _condition:
            _active_task_id=ident
            _current={'kind':kind,'task_id':ident if kind=='manual' else None,
                      'job_id':jid,'progress':0,
                      'note':'Preparando marcação' if kind=='manual' else 'Refazendo enquadramento' if kind=='edit' else 'Preparando corte automático',
                      'cancelable':kind=='manual','cancel_requested':False,
                      'cancel_event':cancel_event}
        e=_engine
        requeued=False
        try:
            if not _wait_for_resources(e,cancel_event):
                if kind=='manual' and cancel_event.is_set():
                    _mark_transition(e,ident,'cancelled','Cancelado pelo usuário',('pending','rendering'))
                elif not cancel_event.is_set():
                    raise WorkUnavailable('Tempo limite aguardando recursos; tarefa preservada para nova tentativa.')
                continue
            if kind=='edit':
                row=e.qry("SELECT * FROM clip_edits WHERE id=? AND state='pending'",(ident,),True)
                if not row:continue
                from .clip_reedit import EXTENSIONS, EditSourceUnavailable
                window=e.edition_window(row['parent_id'],row['mode']) if row['mode'] in EXTENSIONS else e.original_window(row['parent_id'])
                if not window:raise EditSourceUnavailable('Gravação original indisponível')
                parent=e.qry('SELECT score FROM clips WHERE id=?',(row['parent_id'],),True)
                if not parent:raise ValueError('Clipe original removido')
                if not e.exe("UPDATE clip_edits SET state='rendering',attempts=attempts+1,updated=? WHERE id=? AND state='pending'",(time.time(),ident)):continue
                manifest,original=window
                result=e.render_clip(jid,original,parent['score'],offset=manifest['offset'],seconds=manifest['duration'],priority='edit',clip_id=ident,edit_parent=row['parent_id'],edit_mode=row['mode'])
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
            result=ident if existing else e.render_clip(jid,list(files),score,offset=offset,seconds=duration,
                                 manual=(kind=='manual'),priority=kind,
                                 cancel_event=cancel_event if kind=='manual' else None,
                                 clip_id=ident)
            if result:
                _record_result(e,task,'saved','Clipe salvo em Meus cortes')
            if kind=='auto' and result is None:
                # A queued manual mark may preempt the encoder. Keep the task and its files.
                requeued=_requeue_interrupted_auto(task)
            elif kind=='auto' and result:
                _remove_auto_candidate(e,task)
            if kind=='manual':
                if cancel_event.is_set():
                    _mark_transition(e,ident,'cancelled','Cancelado pelo usuário',('rendering',))
                elif result:
                    e.exe('UPDATE marks SET status="done",clip_id=?,note=? WHERE id=? AND status="rendering"',
                          (result,f'Clipe salvo ({round(duration)}s)',ident))
                else:
                    e.exe('UPDATE marks SET status="pending",note=? WHERE id=? AND status="rendering"',
                          ('A edição foi interrompida; será tentada novamente',ident))
        except WorkUnavailable as exc:
            if kind=='edit':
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
            if kind=='edit':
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
            if kind!='edit' and not already_saved:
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
                _active_task_id=None
                _current={'kind':None,'task_id':None,'job_id':None,'progress':0,'note':'',
                          'cancelable':False,'cancel_requested':False,'cancel_event':None}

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
