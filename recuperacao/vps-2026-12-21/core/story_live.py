"""Work-queue adapter for a single complete story. Never runs in capture I/O."""
from dataclasses import dataclass
import hashlib,math,os,re,json,tempfile,stat
from pathlib import Path
from . import story_cursor as cursor
from .story_cursor import review_closed_audio
from .context_v27 import score_at_least
from publisher_local.export_registry import clip_deleted

ID=re.compile(r'[0-9a-f]{32}')

@dataclass(frozen=True)
class State:
    status:str
    clip_id:str|None=None
    end:float|None=None

def path_for(engine,jid,mark_id=None):
    if not ID.fullmatch(jid) or (mark_id is not None and not ID.fullmatch(mark_id)):
        raise ValueError('ID da gravação ou marcação inválido')
    return engine.DATA/'sessions'/jid/('single-story.json' if mark_id is None else f'single-story-{mark_id}.json')

def positions(segments):
    at=0.;lo=0.;connection=None
    for i,item in enumerate(segments):
        duration=float(item['dur'])
        if not math.isfinite(duration) or duration<=0:raise ValueError('Índice de captura inválido')
        k=item['connection']
        if connection!=k:lo=at;connection=k
        end=at+duration
        yield i,lo,at,end,k,item
        at=end

def _future_floor(state_path):
    """Explicit recovery boundary; old modules never parse it as a story."""
    p=state_path.with_name('story-auto-future-floor.json')
    try:fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    except FileNotFoundError:return 0.
    with os.fdopen(fd,encoding='ascii') as f:
        raw=json.loads(f.read(1025))
    value=raw.get('left')
    if (raw.get('v')!=1 or not isinstance(value,(int,float)) or isinstance(value,bool)
            or not math.isfinite(value) or value<0 or not ID.fullmatch(raw.get('parked_id',''))):
        raise ValueError('Limite de retomada inválido')
    return float(value)


def park_stalled_auto(engine,jid,segments,*,expected_clip,expected_connection):
    """Guarded checkpoint migration, intended only with pilot worker idle.

    Preserves the uncompleted material via the original, durable pinned record.
    This is not an end, a render, or a license to reopen a historical clip.
    """
    p=path_for(engine,jid)
    with cursor._lock(p):
        state=cursor.load(p)
        if state.end is not None or state.clip_id!=expected_clip or state.connection!=expected_connection:
            raise ValueError('Retomada recusada: tarefa mudou ou confirmou um fim')
        rows=list(positions(segments))
        if not rows or rows[-1][4]!=state.connection or rows[-1][3]<=state.cursor:
            raise ValueError('Retomada sem fronteira de captura segura')
        edge=rows[-1][3]
        floor=p.with_name('story-auto-future-floor.json')
        archive=p.with_name(f'single-parked-auto-{state.clip_id}.json')
        if floor.exists() or archive.exists():raise FileExistsError('Retomada já registrada')
        fd,tmp=tempfile.mkstemp(prefix='.story-floor-',dir=p.parent)
        try:
            with os.fdopen(fd,'w',encoding='ascii') as f:
                json.dump({'v':1,'left':edge,'parked_id':state.clip_id},f,allow_nan=False)
                f.flush();os.fsync(f.fileno())
            os.link(p,archive,follow_symlinks=False)
            try:os.link(tmp,floor,follow_symlinks=False)
            except BaseException:
                archive.unlink()
                raise
            fd=os.open(p.parent,os.O_RDONLY|os.O_DIRECTORY)
            try:
                os.fsync(fd)
                p.unlink()
                os.fsync(fd)
            finally:os.close(fd)
        finally:Path(tmp).unlink(missing_ok=True)
        return archive,floor,edge


def admit_auto(engine,jid,segments,*,lastclip,minimum):
    state_path=path_for(engine,jid)
    try:return cursor.load(state_path)
    except FileNotFoundError:pass
    from .render_queue_v28 import fresh_source
    lastclip=max(lastclip,_future_floor(state_path))
    old_connections={cursor.load(p).connection for p in state_path.parent.glob('single-incomplete-auto-*.json')}
    for i,lo,a,b,k,item in positions(segments):
        anchor=(a+b)/2
        if anchor<max(15,lastclip+10) or not score_at_least(item.get('score'),minimum):
            continue
        if not fresh_source(item) or k=='unavailable' or k in old_connections:continue
        left=max(lo,lastclip,anchor-12,0.)
        cid=hashlib.sha256(f'single-story-v1:{jid}:{k}:{left:.3f}'.encode()).hexdigest()[:32]
        if clip_deleted(engine.DATA,cid) or engine.qry('SELECT id FROM clips WHERE id=?',(cid,),True):continue
        return cursor.open_story(state_path,left,k,float(item['score']),cid)
    return None

# Bound extra review work per live. This is not an editorial duration limit:
# every active candidate can continue waiting for a real ending.
MAX_AUTO_CANDIDATES=3
_PARALLEL=re.compile(r'single-auto-([a-f0-9]{32})[.]json')

def active_auto(engine,jid):
    primary=path_for(engine,jid)
    result=[]
    for path in (primary,*sorted(primary.parent.glob('single-auto-*.json'))):
        m=_PARALLEL.fullmatch(path.name)
        if path!=primary and m is None:continue
        try:state=cursor.load(path)
        except FileNotFoundError:continue
        if m and state.clip_id!=m[1]:raise ValueError('Candidato de história inconsistente')
        result.append((path,state))
    return sorted(result,key=lambda pair:(pair[1].left,pair[1].clip_id))

def auto_task_path(engine,jid,cid):
    if cid is None:return path_for(engine,jid)
    if not ID.fullmatch(cid):raise ValueError('ID do candidato inválido')
    primary=path_for(engine,jid)
    parallel=primary.with_name(f'single-auto-{cid}.json')
    if parallel.is_file():return parallel
    return primary

def _register_auto(engine,jid,opening,cid,*,gap,expected=None):
    primary=path_for(engine,jid)
    # Separate lock protects pool membership; never hold a checkpoint lock
    # here, as the worker may be recording a closing proof independently.
    with cursor._lock(primary.with_name('single-auto-pool')):
        active=active_auto(engine,jid)
        if any(s.clip_id==cid for _,s in active):return True
        if expected is not None and expected not in active:return False
        if len(active)>=MAX_AUTO_CANDIDATES:return False
        if any(s.connection==opening.connection and
               (abs(opening.at-s.left)<gap or
                (s.end is not None and s.left<=opening.at<s.end))
               for _,s in active):return False
        if (clip_deleted(engine.DATA,cid) or any(
                primary.with_name(f'single-{kind}-{cid}.json').exists()
                for kind in ('delivery','incomplete-auto','parked-auto')) or engine.qry(
                'SELECT id FROM clips WHERE id=? OR (job_id=? AND sequence_start<=? '
                'AND sequence_start+duration>?) LIMIT 1',(cid,jid,opening.at,opening.at),True)):
            return False
        cursor.open_story(primary.with_name(f'single-auto-{cid}.json'),
                          opening.at,opening.connection,opening.score,cid)
        return True

def register_opening(engine,jid,path,expected,opening,cid):
    # The caller proved a new opening in this recording; do not replace the
    # cursor which observed it. Each candidate still needs its own ending.
    if (expected.end is not None or opening.connection!=expected.connection
            or opening.at<expected.left+45.):return False
    return _register_auto(engine,jid,opening,cid,gap=45.,expected=(path,expected))

def admit_parallel(engine,jid,segments,*,lastclip,minimum):
    from .render_queue_v28 import fresh_source,MAX_AUTO_SOURCE_AGE
    from .story_independent_open import Opening
    active=active_auto(engine,jid)
    if not active or len(active)>=MAX_AUTO_CANDIDATES:return None
    rows=list(positions(segments))
    if not rows:return None
    total=rows[-1][3];current=rows[-1][4]
    floor=max(lastclip,_future_floor(path_for(engine,jid)))
    now=__import__('time').time()
    options=[]
    for _,lo,a,b,k,item in reversed(rows):
        anchor=(a+b)/2.
        if total-anchor>MAX_AUTO_SOURCE_AGE:break
        if (k!=current or k=='unavailable' or anchor<max(15.,floor+10.)
                or not score_at_least(item.get('score'),minimum)
                or not fresh_source(item,now=now)):continue
        left=max(lo,floor,anchor-12.,0.)
        if any(s.connection==k and (left<s.left+90. or
                (s.end is not None and left<s.end)) for _,s in active):continue
        options.append((float(item['score']),-left,k))
    for score,negative,k in sorted(options,reverse=True):
        left=-negative
        cid=hashlib.sha256(f'single-story-parallel:{jid}:{k}:{left:.3f}'.encode()).hexdigest()[:32]
        if _register_auto(engine,jid,Opening(left,k,score),cid,gap=90.):
            return cursor.load(auto_task_path(engine,jid,cid))
    return None

def admit_manual(engine,jid,segments,mark_id,anchor):
    p=path_for(engine,jid,mark_id)
    try:return cursor.load(p)
    except FileNotFoundError:pass
    for _,lo,a,b,k,item in positions(segments):
        if a<=anchor<b and k!='unavailable' and Path(item['path']).is_file():
            return cursor.open_story(p,max(lo,anchor-25),k,99.,mark_id)
    return None

def step(engine,jid,segments,*,manual=False,mark_id=None,cancel_event=None,closed=False,expected_clip=None):
    if manual!=(mark_id is not None):raise ValueError('Marcação incompatível')
    f=path_for(engine,jid,mark_id) if manual else auto_task_path(engine,jid,expected_clip)
    try:saved=cursor.load(f)
    except FileNotFoundError:return State("superseded")
    if expected_clip is not None and saved.clip_id!=expected_clip:return State("superseded")
    if cancel_event and cancel_event.is_set():return State('cancelled')
    if clip_deleted(engine.DATA,saved.clip_id):return State('deleted')
    if saved.end is not None:
        from .vps_inbox_server import lookup,file_manifest
        found=lookup(engine,0.,saved.clip_id)
        if found is not None:
            if found.get('job_id')!=jid or not file_manifest(engine.DATA,found).get('single_story'):
                raise ValueError('Registro anterior não corresponde à história')
            return State('capped' if saved.bounded else 'saved',saved.clip_id,saved.end)
    stop=None;interrupted=False
    for _,lo,a,b,k,_ in positions(segments):
        if stop is None:
            if a<=saved.left<b and k==saved.connection:stop=b
        elif k!=saved.connection:interrupted=True;break
        else:stop=b
    if stop is None:return State('source_missing')
    # At the safety ceiling, the source is real and contiguous. Do not await a semantic proof forever.
    saved=cursor.limit_story(f,saved,stop)
    if saved.end is None:
        terminal=bool(closed or interrupted)
        if cursor.next_probe(saved,stop,saved.connection,terminal=terminal) is None:
            return State('interrupted' if interrupted else 'incomplete' if closed else 'waiting')
        options={'terminal':True} if terminal else {}
        observed=review_closed_audio(engine,jid,segments,f,stop,saved.connection,cancel_event,**options)
        if observed.end is None:return State('reviewed' if observed!=saved else 'retry')
        saved=cursor.limit_story(f,observed,stop)
    p=cursor.finish_probe(saved)
    if p is None and not saved.bounded:return State('waiting')
    if not manual and engine.qry(
            'SELECT id FROM clips WHERE job_id=? AND id<>? AND capture_accepted=1 '
            'AND sequence_start<? AND sequence_start+duration>? LIMIT 1',
            (jid,saved.clip_id,saved.end-.25,saved.left+.25),True):
        # An independently finished candidate may already cover this span.
        # Keep the complete proof and original instead of emitting overlaps.
        return State('overlap',saved.clip_id,saved.end)
    result=engine.render_confirmed_story(jid,saved.clip_id,segments,saved.left,saved.end,saved.score,
                                        probes=() if saved.bounded else (p,),available=stop,manual=manual,cancel_event=cancel_event,bounded=saved.bounded)
    return State('capped' if saved.bounded else 'saved',result,saved.end) if result else State('retry')


def close_checkpoint(engine,jid,cid,*,manual=False,reason):
    p=path_for(engine,jid,cid) if manual else auto_task_path(engine,jid,cid)
    if reason=='saved':
        target=p.with_name(f'single-delivery-{cid}.json')
    elif reason in ('interrupted','incomplete','deleted','cancelled','overlap'):
        tag='manual' if manual else 'auto'
        target=p.with_name(f'single-incomplete-{tag}-{cid}.json')
    else:raise ValueError('Desfecho da tarefa inválido')
    with cursor._lock(p):
        try:state=cursor.load(p)
        except FileNotFoundError:
            if target.is_file():return
            raise
        if state.clip_id!=cid or (reason=='saved' and state.end is None):
            raise ValueError('Checkpoint não corresponde ao corte')
        try:os.link(p,target,follow_symlinks=False)
        except FileExistsError:
            if cursor.load(target)!=state:raise ValueError('Conflito de histórico')
        descriptor=os.open(p.parent,os.O_RDONLY|os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
            p.unlink()
            os.fsync(descriptor)
        finally:os.close(descriptor)
