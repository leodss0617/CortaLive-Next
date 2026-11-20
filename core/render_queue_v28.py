"""Non-blocking, manual-first clip rendering for CortaLive.
Capture threads never wait for a multi-minute video edit.
"""
from __future__ import annotations
import heapq
import itertools
import threading
import time
from pathlib import Path

_guard=threading.RLock()
_condition=threading.Condition(_guard)
_heap=[]
_keys=set()
_serial=itertools.count()
_started=False
_engine=None
_current={'kind':None,'job_id':None,'progress':0,'note':''}
MAX_AUTO_PENDING=1

def snapshot():
    with _guard:
        return {'current':dict(_current),'queued':len(_heap),
                'manual_queued':sum(t[2][0]=='manual' for t in _heap)}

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

def start(engine):
    global _started,_engine
    with _condition:
        _engine=engine
        if _started:return
        _started=True
        threading.Thread(target=_worker,name='cortalive-render-priority',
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
        if plan is None:continue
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
            _current={'kind':kind,'job_id':jid,'progress':0,
                      'note':'Preparando marcação' if kind=='manual' else 'Preparando corte automático'}
        e=_engine
        try:
            if kind=='manual':
                row=e.qry('SELECT status FROM marks WHERE id=?',(ident,),True)
                if not row or row['status']!='pending':continue
                e.exe('UPDATE marks SET status="rendering",note="Preparando vídeo" WHERE id=?',(ident,))
            else:
                # Do not take time away from a new manual mark.
                if e.qry('SELECT id FROM marks WHERE job_id=? AND status IN ("pending","rendering") LIMIT 1',(jid,)):
                    continue
            result=e.render_clip(jid,list(files),score,offset=offset,seconds=duration,
                                 manual=(kind=='manual'),priority=kind)
            if kind=='manual':
                if result:
                    e.exe('UPDATE marks SET status="done",clip_id=?,note=? WHERE id=?',
                          (result,f'Clipe salvo ({round(duration)}s)',ident))
                else:
                    e.exe('UPDATE marks SET status="pending",note=? WHERE id=?',
                          ('A edição foi interrompida; será tentada novamente',ident))
        except Exception as exc:
            message=(str(exc).splitlines()[-1] if str(exc) else type(exc).__name__)[:200]
            if kind=='manual':
                e.exe('UPDATE marks SET status="error",note=? WHERE id=?',(message,ident))
            try:
                folder=e.DATA/'sessions'/jid
                folder.mkdir(parents=True,exist_ok=True)
                with (folder/'render.log').open('a',encoding='utf-8') as out:
                    out.write(f'{kind}:{ident}: {message}\n')
            except OSError:pass
        finally:
            with _condition:
                _keys.discard(f'{kind}:{ident}' if kind=='manual' else f'auto:{jid}:{ident}')
                _current={'kind':None,'job_id':None,'progress':0,'note':''}

def recover(job_id,include_errors=False):
    """Find recordings preserved on disk and requeue manually marked moments.
    Does not restart or modify the original livestream capture.
    """
    e=_engine
    if e is None:return {'scheduled':0,'reason':'renderer not started'}
    folder=e.DATA/'sessions'/job_id
    if not folder.is_dir():return {'scheduled':0,'reason':'no saved capture'}
    files=sorted(folder.glob('connection_*/seg_*.ts'))
    if not files:return {'scheduled':0,'reason':'no saved segments'}
    # Initial segments may have been pruned. Rebuild a best-effort playable timeline.
    parts=[]
    for file in files:
        duration=e.check_media(file)
        if duration>=3:
            parts.append({'path':str(file),'dur':duration,'score':70})
    if not parts:return {'scheduled':0,'reason':'no readable segment'}
    if include_errors:
        e.exe('UPDATE marks SET status="pending",note="Tentativa de recuperação" WHERE job_id=? AND status="error"',
              (job_id,))
    before=snapshot()['queued']
    schedule(job_id,parts,final=True)
    return {'scheduled':max(0,snapshot()['queued']-before),'segments':len(parts),
            'available_seconds':round(sum(p['dur'] for p in parts),1)}
