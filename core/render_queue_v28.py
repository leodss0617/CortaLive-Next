"""Non-blocking, manual-first clip rendering for CortaLive.
Capture threads never wait for a multi-minute video edit.
"""
from __future__ import annotations
import heapq
import itertools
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
MAX_AUTO_PENDING=1

def snapshot():
    with _guard:
        current={k:v for k,v in _current.items() if k!='cancel_event'}
        tasks=[{'kind':task[0], 'task_id':task[2] if task[0]=='manual' else None,
                'job_id':task[1], 'cancelable':task[0]=='manual'}
               for _,_,task in sorted(_heap)]
        return {'current':current,'queued':len(_heap),
                'manual_queued':sum(t[2][0]=='manual' for t in _heap),
                'tasks':tasks}


def _defer_unavailable_task(task, engine):
    kind, _, ident = task[:3]
    if kind == 'manual':
        changed = engine.exe('UPDATE marks SET status=?,note=? WHERE id=? AND status IN ("pending","rendering")',
                             ('pending', 'Aguardando recuperação da RAM física e da swap; marcação preservada', ident))
        if not changed:
            return False
    with _condition:
        heapq.heappush(_heap, (0 if kind == 'manual' else 10, next(_serial), task))
        _condition.notify_all()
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
        _keys.discard(entry[2][0]+':'+entry[2][2])
        _condition.notify_all()
        return {'cancelled':True,'state':'cancelled'}

def update_progress(percent,note=''):
    with _guard:
        _current['progress']=max(0,min(100,int(percent)))
        if note:_current['note']=note

def manual_pending():
    with _guard:
        return any(task[2][0]=='manual' for task in _heap)

def _enqueue(priority,key,task):
    with _condition:
        if key in _keys:return False
        _keys.add(key)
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


def _resource_watchdog():
    while True:
        time.sleep(15)
        engine = _engine
        if engine is None:
            continue
        try:
            _release_idle_cache(engine, engine.RESOURCE_MODE.snapshot())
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
        threading.Thread(target=_resource_watchdog,name='cortalive-memory-watchdog',
                         daemon=True).start()

def schedule(job_id,completed,centers=None,lastclip=-999.,final=False):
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
        if duration<45 or (not final and duration<89.5):continue
        _enqueue(0,'manual:'+m['id'],('manual',job_id,m['id'],tuple(files),offset,duration,99))
    # A requested mark always comes before automatic scoring/editing.
    if e.qry('SELECT id FROM marks WHERE job_id=? AND status IN ("pending","rendering") LIMIT 1',(job_id,)):
        return lastclip
    if centers is None:return lastclip
    with _guard:
        if sum(t[2][0]=='auto' for t in _heap)>=MAX_AUTO_PENDING:return lastclip
        if _current['kind']=='auto':return lastclip
    cursor=0.
    for i,item in enumerate(segments):
        anchor=cursor+float(item['dur'])/2
        cursor+=float(item['dur'])
        if i in centers or item['score']<e.MIN_AUTO_SCORE or anchor<45:
            continue
        if anchor-lastclip<120:continue
        half=context.planned_half(anchor,total,segments,final=final)
        if half is None:continue
        plan=context.clip_slice(segments,anchor,total,half)
        if plan is None:continue
        files,offset,duration=plan
        if duration<89.5:continue
        if _enqueue(10,f'auto:{job_id}:{i}',('auto',job_id,str(i),tuple(files),
                                               offset,duration,float(item['score']))):
            centers.add(i)
            return anchor
    return lastclip

def _worker():
    global _current
    while True:
        with _condition:
            while not _heap:_condition.wait()
            _,_,task=heapq.heappop(_heap)
            kind,jid,ident,files,offset,duration,score=task
            cancel_event=threading.Event()
            _current={'kind':kind,'task_id':ident if kind=='manual' else None,
                      'job_id':jid,'progress':0,
                      'note':'Preparando marcação' if kind=='manual' else 'Preparando corte automático',
                      'cancelable':kind=='manual','cancel_requested':False,
                      'cancel_event':cancel_event}
        e=_engine
        requeued=False
        try:
            from .engine import RESOURCE_MODE
            def release_under_pressure(state):
                if state['enabled'] and state['pressure'] == 'high':
                    with e.TRANSCRIBE_LOCK:
                        RESOURCE_MODE.release_idle_caches(e.MODEL_CACHE.clear)
            if not RESOURCE_MODE.wait_until_ready(cancel_event, on_deferred=release_under_pressure):
                if kind=='manual' and cancel_event.is_set():
                    _mark_transition(e,ident,'cancelled','Cancelado pelo usuário',('pending','rendering'))
                continue
            if kind=='auto' and manual_pending():
                with _condition:
                    heapq.heappush(_heap,(10,next(_serial),task))
                    _current={'kind':None,'task_id':None,'job_id':None,'progress':0,'note':'','cancelable':False,'cancel_requested':False,'cancel_event':None}
                    _condition.notify_all()
                    requeued=True
                continue
            if kind=='manual':
                if not _mark_transition(e,ident,'rendering','Preparando vídeo',('pending',)):
                    continue
            else:
                # Do not take time away from a new manual mark.
                if e.qry('SELECT id FROM marks WHERE job_id=? AND status IN ("pending","rendering") LIMIT 1',(jid,)):
                    continue
            result=e.render_clip(jid,list(files),score,offset=offset,seconds=duration,
                                 manual=(kind=='manual'),priority=kind,
                                 cancel_event=cancel_event if kind=='manual' else None)
            if kind=='auto' and result is None:
                # render_clip returns None when a queued manual mark preempts
                # the automatic encoder. Preserve the task and its protected files.
                requeued=_requeue_interrupted_auto(task)
            if kind=='manual':
                if cancel_event.is_set():
                    _mark_transition(e,ident,'cancelled','Cancelado pelo usuário',('rendering',))
                elif result:
                    e.exe('UPDATE marks SET status="done",clip_id=?,note=? WHERE id=? AND status="rendering"',
                          (result,f'Clipe salvo ({round(duration)}s)',ident))
                else:
                    e.exe('UPDATE marks SET status="pending",note=? WHERE id=? AND status="rendering"',
                          ('A edição foi interrompida; será tentada novamente',ident))
        except WorkUnavailable:
            if kind == 'manual' and cancel_event.is_set():
                _mark_transition(e, ident, 'cancelled', 'Cancelado pelo usuário', ('pending', 'rendering'))
            else:
                requeued = _defer_unavailable_task(task, e)
        except Exception as exc:
            message=(str(exc).splitlines()[-1] if str(exc) else type(exc).__name__)[:200]
            if kind=='manual' and not cancel_event.is_set():
                e.exe('UPDATE marks SET status="error",note=? WHERE id=? AND status="rendering"',(message,ident))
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
                    _keys.discard(f'{kind}:{ident}' if kind=='manual' else f'auto:{jid}:{ident}')
                _current={'kind':None,'task_id':None,'job_id':None,'progress':0,'note':'',
                          'cancelable':False,'cancel_requested':False,'cancel_event':None}

def recover(job_id,include_errors=False):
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
    return {'scheduled':max(0,snapshot()['queued']-before),'segments':len(parts),
            'available_seconds':round(sum(p['dur'] for p in parts),1)}
