"""One optional VPS render slot. Original quality, authenticated media transfer.

A remote result is temporary and never registered in the VPS publishing gallery.
Only the originating engine commits the clip ID, with the original source manifest.
"""
from __future__ import annotations
import base64,contextlib,hashlib,hmac,json,math,os,re,shutil,signal,socket,stat,subprocess,sys,threading,time
from pathlib import Path
from urllib.request import Request,HTTPRedirectHandler,build_opener
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None
_opener=build_opener(NoRedirect())

MAX_SOURCE=600*1024*1024
MAX_RESULT=600_000_000
TTL=1800
ID=re.compile(r'[a-f0-9]{32}')
SHA=re.compile(r'[a-f0-9]{64}')
_slot=threading.Lock()
_cancel_guard=threading.RLock()
_active=None
CANCEL_TTL=24*3600

class RenderCancelled(Exception):
    pass

class ActiveRender:
    def __init__(self,cid,connection):
        self.cid=cid
        self.connection=connection
        self.cancel=threading.Event()
        self.worker_quiet=True

def _cancellation_path(engine,cid):
    if not ID.fullmatch(cid):raise ValueError('ID inválido')
    base=engine.DATA/'remote-renders'
    sub=base/'.cancellations'
    if base.is_symlink() or sub.is_symlink():raise ValueError('Diretório inválido')
    return sub/(cid+'.json')

def _is_cancelled(engine,cid):
    marker=_cancellation_path(engine,cid)
    try:
        st=marker.lstat()
        if not stat.S_ISREG(st.st_mode):raise ValueError('Registro inválido')
        return time.time()-st.st_mtime<CANCEL_TTL
    except FileNotFoundError:return False

def _record_cancel(engine,cid):
    marker=_cancellation_path(engine,cid)
    marker.parent.mkdir(mode=0o700,exist_ok=True)
    # Atomic durable marker, independent of the job directory (which an
    # upload may still be creating).
    temp=marker.parent/(cid+'.new')
    try:
        with temp.open('xb') as f:
            f.write(b'{}');f.flush();os.fsync(f.fileno())
        os.replace(temp,marker)
        d=os.open(marker.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:os.fsync(d)
        finally:os.close(d)
    finally:temp.unlink(missing_ok=True)

def cancel_render(handler,engine,cid):
    if not allowed(handler,engine):return handler.out(403,{'error':'Não autorizado'})
    try:
        with _cancel_guard:
            active=_active if _active is not None and _active.cid==cid else None
            p=folder(engine,cid)
            current=read_json(p/'status.json').get('state')
            deleted=remote_deleted(engine,cid)
            if active is None and (deleted or current in ('DONE','ACKED')):
                code=200
                body={'state':'DELETED' if deleted else current,'quiescent':True}
            else:
                if not _is_cancelled(engine,cid):_record_cancel(engine,cid)
                if active is None:
                    code=200
                    body={'state':'CANCELLED','quiescent':True}
                else:
                    active.cancel.set()
                    if active.connection is not None:
                        # Unblock a partially received body without killing
                        # its server thread or sending an early success.
                        try:active.connection.shutdown(socket.SHUT_RD)
                        except OSError:pass
                    code=202
                    body={'state':'CANCELLING','quiescent':False}
        return handler.out(code,body)
    except (OSError,ValueError):return handler.out(503,{'error':'Não foi possível confirmar o cancelamento'})

def _release_active(active):
    global _active
    with _cancel_guard:
        if _active is not active:raise RuntimeError('Operação de renderização mudou')
        _active=None
        _slot.release()

ROOT=Path(__file__).resolve().parent.parent

def write_json(p,d):
    p=Path(p);tmp=p.with_suffix('.tmp')
    tmp.write_text(json.dumps(d,ensure_ascii=False,allow_nan=False),encoding='utf8')
    os.replace(tmp,p)

def read_json(p):
    try:return json.loads(Path(p).read_text(encoding='utf8'))
    except (OSError,ValueError):return {}

def digest(p):
    with Path(p).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def disk_ready(data, source_size=MAX_SOURCE):
    from .disk_guard import minimum_free_gb_from_environment
    reserve=max(2.,minimum_free_gb_from_environment(os.environ.get('CORTALIVE_MIN_FREE_GB','2')))
    # Uploaded original, intermediate remux, final MP4 and scratch allowance.
    needed=int(reserve*1024**3)+2*source_size+MAX_RESULT+128*1024**2
    return shutil.disk_usage(data).free>=needed

def enabled(engine):
    return (engine.DATA/'remote-render.enabled').is_file()

def validated(meta):
    if not isinstance(meta,dict):raise ValueError('Metadados inválidos')
    cid=meta.get('id');sha=meta.get('sha256')
    if not isinstance(cid,str) or not ID.fullmatch(cid) or not isinstance(sha,str) or not SHA.fullmatch(sha):raise ValueError('Identidade inválida')
    for k,lo,hi in (('duration',5,300),('offset',0,120),('score',0,100)):
        x=meta.get(k)
        if type(x) not in (float,int) or not math.isfinite(x) or not lo<=x<=hi:raise ValueError('Janela inválida')
    name=meta.get('source_name','')
    if not isinstance(name,str) or len(name)>70 or any(ord(c)<32 for c in name):raise ValueError('Nome inválido')
    platform=meta.get('platform')
    if platform not in ('kick','twitch','youtube','tiktok'):raise ValueError('Plataforma inválida')
    from .dynamic_layout import normalize_preference,validate_context
    opening=meta.get('opening_review',False)
    if type(opening) is not bool:raise ValueError('Revisão de abertura inválida')
    return {k:meta[k] for k in ('id','sha256','duration','offset','score','platform')}|{'offset':round(meta['offset'],6),'source_name':name,'camera':normalize_preference(str(meta.get('camera','auto'))[:40]),'context':validate_context(meta.get('context'),meta['duration']),'opening_review':opening}

def folder(engine,cid):
    if not ID.fullmatch(str(cid)):raise ValueError('ID inválido')
    root=engine.DATA/'remote-renders'
    root.mkdir(mode=0o700,exist_ok=True)
    p=root/cid
    if root.is_symlink() or p.is_symlink():raise ValueError('Diretório inválido')
    return p

def cleanup(engine):
    root=engine.DATA/'remote-renders'
    if not root.is_dir():return
    cancel=root/'.cancellations'
    if cancel.is_dir() and not cancel.is_symlink():
        with _cancel_guard:
            for marker in cancel.iterdir():
                if marker.suffix not in ('.json','.new') or not ID.fullmatch(marker.stem):continue
                try:
                    st=marker.lstat()
                    if stat.S_ISREG(st.st_mode) and time.time()-st.st_mtime>=CANCEL_TTL:marker.unlink(missing_ok=True)
                except OSError:pass
    for p in root.iterdir():
        if p.is_symlink() or not p.is_dir() or not ID.fullmatch(p.name):continue
        if time.time()-p.stat().st_mtime>TTL and read_json(p/'status.json').get('state')!='DONE':shutil.rmtree(p)

def remote_deleted(engine,cid):
    from publisher_local.hybrid_remote import HybridRemoteStore
    if not (engine.DATA/'hybrid.sqlite3').is_file():return False
    store=HybridRemoteStore(engine.DATA)
    try:
        return bool(store.db.execute('SELECT 1 FROM hybrid_tombstones WHERE clip_id=?',(cid,)).fetchone())
    finally:store.close()

def remove_deleted_result(engine,cid):
    p=folder(engine,cid)
    if not p.exists():return True
    # Never remove files while a worker may be writing them.
    if not _slot.acquire(False):return False
    try:
        if p.is_symlink():return False
        shutil.rmtree(p)
        return not p.exists()
    finally:_slot.release()

def status(engine,cid):
    if remote_deleted(engine,cid):return {'state':'DELETED'}
    p=folder(engine,cid);s=read_json(p/'status.json')
    if s.get('state') not in ('DONE','ACKED') and _is_cancelled(engine,cid):
        with _cancel_guard:
            active=_active is not None and _active.cid==cid
        return {'state':'CANCELLING' if active else 'CANCELLED','quiescent':not active}
    if s.get('state') in ('UPLOADING','RENDERING') and not _slot.locked():return {'state':'FAILED','note':'Motor reiniciado'}
    return s or {'state':'MISSING'}

def allowed(handler,engine):
    return (enabled(engine) and handler.headers.get('X-CortaLive-Hybrid-Protocol')=='1'
        and hmac.compare_digest(handler.headers.get('Authorization',''),'Bearer '+engine.KEY))

def handle_get(handler,engine,path):
    if path=='/api/hybrid/render-slot':
        if not allowed(handler,engine):return handler.out(403,{'error':'Renderização remota indisponível'})
        from .heavy_work import available_ram_kb
        from . import render_queue_v28 as q
        busy=_slot.locked() or bool(q.snapshot()['current']['kind'])
        return handler.out(200,{'enabled':True,'available':not busy and (available_ram_kb() or 0)>=640*1024 and disk_ready(engine.DATA) and engine.RESOURCE_MODE.admit_work()})
    match=re.fullmatch(r'/api/hybrid/render/([a-f0-9]{32})(/video)?',path)
    if not match:return handler.out(404,{'error':'Rota inválida'})
    if not allowed(handler,engine):return handler.out(403,{'error':'Renderização remota indisponível'})
    cid=match.group(1);s=status(engine,cid)
    if match.group(2):
        p=folder(engine,cid)/'result.mp4'
        if s.get('state')!='DONE' or p.is_symlink() or not p.is_file():return handler.out(404,{'error':'Vídeo indisponível'})
        return handler.servefile(p,'video/mp4')
    return handler.out(200,s)

def acknowledge_result(handler,engine,cid):
    if not allowed(handler,engine):return handler.out(403,{'error':'Não autorizado'})
    expected=handler.headers.get('X-CortaLive-Result-SHA256','')
    if not SHA.fullmatch(expected):return handler.out(400,{'error':'Hash inválido'})
    if not _slot.acquire(False):return handler.out(503,{'error':'Vaga ocupada'})
    try:
        p=folder(engine,cid);s=read_json(p/'status.json')
        if not s:return handler.out(404,{'error':'Resultado ausente'})
        if s.get('state') not in ('DONE','ACKED') or not hmac.compare_digest(str(s.get('sha256','')),expected):
            return handler.out(409,{'error':'Identidade não confirmada'})
        # Client has verified and committed the result on the origin device.
        # Keep only a receipt; repeating this request is safe.
        (p/'result.mp4').unlink(missing_ok=True)
        (p/'source.mkv').unlink(missing_ok=True)
        shutil.rmtree(p/'isolated',ignore_errors=True)
        write_json(p/'status.json',{'state':'ACKED','sha256':expected})
        return handler.out(200,{'state':'ACKED','sha256':expected})
    except OSError:return handler.out(503,{'error':'Limpeza pendente'})
    finally:_slot.release()

def handle_post(handler,engine,path):
    global _active
    cancel=re.fullmatch(r'/api/hybrid/render/([a-f0-9]{32})/cancel',path)
    if cancel:return cancel_render(handler,engine,cancel.group(1))
    receipt=re.fullmatch(r'/api/hybrid/render/([a-f0-9]{32})/ack',path)
    if receipt:return acknowledge_result(handler,engine,receipt.group(1))
    match=re.fullmatch(r'/api/hybrid/render/([a-f0-9]{32})',path)
    if not match:return handler.out(404,{'error':'Rota inválida'})
    if not allowed(handler,engine) or handler.headers.get('X-CortaLive-Media-Consent')!='yes':
        return handler.out(403,{'error':'Renderização remota indisponível'})
    try:
        cid=match.group(1);size=int(handler.headers.get('Content-Length','0'))
        raw=handler.headers.get('X-CortaLive-Render-Metadata','')
        if len(raw)>12000 or not 1<=size<=MAX_SOURCE:raise ValueError('Mídia fora do limite')
        meta=validated(json.loads(base64.urlsafe_b64decode(raw)))
        if meta['id']!=cid:raise ValueError('Identidade inválida')
        p=folder(engine,cid)
        old=status(engine,cid)
        if old.get('state')=='DELETED':return handler.out(410,{'error':'Clipe excluído'})
        if old.get('state')=='ACKED':return handler.out(200,old)
        if old.get('state')=='DONE':
            prior=read_json(p/'meta.json')
            if (any(prior.get(k)!=meta[k] for k in ('sha256','duration','offset','camera')) or
                    (old.get('opening_trim',0) and not meta['opening_review'])):
                return handler.out(409,{'error':'ID já utilizado'})
            return handler.out(200,old)
    except (ValueError,TypeError,OSError,KeyError):return handler.out(400,{'error':'Pedido inválido'})
    try:
        with _cancel_guard:
            # These checks and the claim are atomic against cancellation.
            if _is_cancelled(engine,cid):
                claim=(409,{'state':'CANCELLED','error':'Renderização cancelada'})
            elif not _slot.acquire(False):
                claim=(503,{'error':'Vaga remota ocupada'})
            else:
                claim=None
                assigned=False
                try:
                    # A prior request may have completed since the initial check.
                    fresh=read_json(p/'status.json')
                    if fresh.get('state')=='ACKED':
                        claim=(200,fresh)
                    elif fresh.get('state')=='DONE':
                        prior=read_json(p/'meta.json')
                        if (any(prior.get(k)!=meta[k] for k in ('sha256','duration','offset','camera')) or
                                (fresh.get('opening_trim',0) and not meta['opening_review'])):
                            claim=(409,{'error':'ID já utilizado'})
                        else:claim=(200,fresh)
                    else:
                        active=ActiveRender(cid,handler.connection)
                        _active=active
                        assigned=True
                finally:
                    if not assigned:_slot.release()
    except (OSError,ValueError):return handler.out(503,{'error':'Registro de cancelamento indisponível'})
    if claim is not None:return handler.out(*claim)
    launched=False
    created=False
    try:
        from .heavy_work import available_ram_kb
        from . import render_queue_v28 as q
        if q.snapshot()['current']['kind'] or (available_ram_kb() or 0)<640*1024 or not disk_ready(engine.DATA,size):
            return handler.out(503,{'error':'Recursos indisponíveis'})
        cleanup(engine)
        if p.exists():shutil.rmtree(p)
        p.mkdir(mode=0o700);created=True
        active_check(active)
        write_json(p/'meta.json',meta);write_json(p/'status.json',{'state':'UPLOADING','progress':0})
        handler.connection.settimeout(30)
        remain=size;sha=hashlib.sha256()
        with (p/'source.mkv').open('xb') as f:
            while remain:
                active_check(active)
                block=handler.rfile.read(min(remain,256*1024))
                active_check(active)
                if not block:raise ValueError('Upload incompleto')
                f.write(block);sha.update(block);remain-=len(block)
        if not hmac.compare_digest(sha.hexdigest(),meta['sha256']):raise ValueError('Hash inválido')
        with _cancel_guard:
            active_check(active)
            active.connection=None
            write_json(p/'status.json',{'state':'RENDERING','progress':1,'note':'Preparando VPS'})
            threading.Thread(target=run_remote,args=(engine,p,active),daemon=True,name='remote-render-slot').start();launched=True
    except (OSError,ValueError,RenderCancelled,RuntimeError):
        if active.cancel.is_set():
            if created:write_json(p/'status.json',{'state':'CANCELLED'})
            return handler.out(409,{'state':'CANCELLED','error':'Renderização cancelada'})
        if created:write_json(p/'status.json',{'state':'FAILED','note':'Upload inválido'})
        return handler.out(400,{'error':'Upload inválido'})
    finally:
        if not launched:
            try:
                if created:(p/'source.mkv').unlink(missing_ok=True)
            finally:_release_active(active)
    return handler.out(202,{'state':'RENDERING','progress':1})

def active_check(active):
    if active.cancel.is_set():raise RenderCancelled()

def _kill_worker(proc):
    try:os.killpg(proc.pid,signal.SIGKILL)
    except ProcessLookupError:pass
    proc.wait(timeout=5)
    # A direct child can exit before its FFmpeg subprocess fully exits.
    # Wait for non-zombie members of our dedicated process group, never
    # reading supplemental process details.
    deadline=time.monotonic()+5
    while True:
        running=False
        for pr in Path('/proc').iterdir():
            if not pr.name.isdecimal():continue
            try:fields=(pr/'stat').read_bytes().rsplit(b') ',1)[-1].split()
            except (FileNotFoundError,ProcessLookupError,PermissionError):continue
            if len(fields)>2 and fields[2]==str(proc.pid).encode() and fields[0] not in (b'Z',b'X',b'x'):
                running=True;break
        if not running:return
        if time.monotonic()>=deadline:raise RuntimeError('Cancelamento remoto ainda não confirmado')
        time.sleep(.05)

def run_remote(engine,p,active):
    from .heavy_work import heavy_work_slot
    proc=None
    try:
        active_check(active)
        with heavy_work_slot(engine.DATA/'heavy-work.lock',blocking=False,min_available_kb=640*1024,resource_mode=engine.RESOURCE_MODE):
            env=dict(os.environ,CORTALIVE_DATA=str(p/'isolated'),CORTALIVE_PUBLISHER_HOME=str(p/'isolated'/'publisher'))
            proc=subprocess.Popen([sys.executable,'-B','-m','core.remote_render',str(p)],cwd=ROOT,env=env,start_new_session=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            active.worker_quiet=False
            deadline=time.monotonic()+1200
            while True:
                if active.cancel.is_set():
                    _kill_worker(proc)
                    active.worker_quiet=True
                    raise RenderCancelled()
                if time.monotonic()>=deadline:
                    _kill_worker(proc)
                    active.worker_quiet=True
                    raise RuntimeError('Tempo limite')
                try:code=proc.wait(timeout=.2);active.worker_quiet=True;break
                except subprocess.TimeoutExpired:pass
            if code or read_json(p/'status.json').get('state')!='DONE':raise RuntimeError('Renderização remota falhou')
    except RenderCancelled:
        if read_json(p/'status.json').get('state')!='DONE':
            write_json(p/'status.json',{'state':'CANCELLED'})
    except Exception as exc:
        previous=read_json(p/'status.json')
        if previous.get('state')!='FAILED':
            code='RESOURCE_BUSY' if isinstance(exc,BlockingIOError) else 'REMOTE_RENDER_FAILED'
            write_json(p/'status.json',{'state':'FAILED','note':'Renderização remota adiada' if code=='RESOURCE_BUSY' else 'Falha na renderização remota','error_code':code})
    finally:
        if active.worker_quiet:
            try:
                (p/'source.mkv').unlink(missing_ok=True)
                shutil.rmtree(p/'isolated',ignore_errors=True)
            finally:_release_active(active)

def child(p):
    from . import engine,render_queue_v28 as q
    from .dynamic_layout import validate_context
    meta=validated(read_json(p/'meta.json'));cid=meta['id']
    # No capture or publication service is started in the isolated render process.
    urls={'kick':'https://kick.com/remote','twitch':'https://twitch.tv/remote','youtube':'https://youtube.com/@remote','tiktok':'https://tiktok.com/@remote/live'}
    job=engine.create(urls[meta['platform']]);jid=job['id'];now=time.time()
    engine.exe('INSERT INTO channel_streams(id,channel_id,channel_key,channel_name,platform,channel_url,stream_id,detected_at,job_id,updated) VALUES(?,?,?,?,?,?,?,?,?,?)',(cid,cid,cid,meta['source_name'],meta['platform'],urls[meta['platform']],cid,now,jid,now))
    engine.exe('UPDATE layouts SET camera=? WHERE job_id=?',(meta['camera'],jid))
    # Local media only: duration and timestamp validation before rendering.
    src=p/'source.mkv'
    actual=engine.check_media(src)
    if not math.isfinite(actual) or actual>450 or actual<meta['offset']+meta['duration']-.5:raise ValueError('Duração original inválida')
    def progress(percent,note=''):
        write_json(p/'status.json',{'state':'RENDERING','progress':min(99,max(0,int(percent))),'note':str(note)[:100]})
    q.update_progress=progress
    from .clip_opening import checked_remote_opening
    window={}
    result=engine.render_clip(jid,[src],meta['score'],offset=meta['offset'],seconds=meta['duration'],clip_id=cid,
                              semantic_override=meta['context'],priority='auto' if meta['opening_review'] else None,
                              opening_enabled=meta['opening_review'],output_window=window,
                              filter_complex_threads=1 if os.environ.get('CORTALIVE_VPS_FILTER_THREADS')=='1' else 2)
    if result!=cid:raise RuntimeError('Renderização incompleta')
    trim=checked_remote_opening(window.get('opening_trim',0),meta['duration'])
    row=engine.qry('SELECT * FROM clips WHERE id=?',(cid,),True)
    media=engine.DATA/'clips'/row['filename']
    if not 0<media.stat().st_size<=MAX_RESULT or abs(row['duration']-(meta['duration']-trim))>.6:raise ValueError('Duração final inválida')
    os.replace(media,p/'result.mp4')
    write_json(p/'status.json',{'state':'DONE','progress':100,'sha256':digest(p/'result.mp4'),'size':(p/'result.mp4').stat().st_size,'duration':row['duration'],'title':row['title'],'transcript':row['transcript'],'opening_trim':trim})

def client_config():
    from publisher_local.hybrid_client import load_config
    cfg=load_config(Path(os.environ.get('CORTALIVE_PUBLISHER_HOME',str(Path.home()/'.cortalive-publisher-local'))))
    return cfg if cfg.get('enabled') and cfg.get('media_consent') else None

def request(cfg,path,data=None,headers=None):
    h={'Authorization':'Bearer '+cfg['token'],'X-CortaLive-Hybrid-Protocol':'1','X-CortaLive-Media-Consent':'yes'}
    h.update(headers or {})
    return _opener.open(Request(cfg['endpoint']+path,data=data,headers=h),timeout=180 if data is not None and hasattr(data,'read') else 45)

def json_request(cfg,path,data=None,headers=None):
    with request(cfg,path,data,headers) as r:
        return json.loads(r.read(65536))

def available(cfg):
    try:return json_request(cfg,'/api/hybrid/render-slot').get('available') is True
    except Exception:return False

def queue_receipt(engine,cid,sha):
    root=engine.DATA/'remote-receipts';root.mkdir(mode=0o700,exist_ok=True)
    write_json(root/(cid+'.json'),{'sha256':sha})

def flush_receipts(engine,cfg):
    root=engine.DATA/'remote-receipts'
    if not root.is_dir():return
    for f in sorted(root.glob('*.json'))[:4]:
        cid=f.stem;sha=read_json(f).get('sha256','')
        if not ID.fullmatch(cid) or not SHA.fullmatch(sha):continue
        try:
            row=engine.qry('SELECT filename FROM clips WHERE id=?',(cid,),True)
            if not row:continue
            media=engine.DATA/'clips'/row['filename']
            if not media.is_file() or media.is_symlink() or digest(media)!=sha:continue
            result=json_request(cfg,'/api/hybrid/render/'+cid+'/ack',b'',{'X-CortaLive-Result-SHA256':sha})
            if result.get('state')=='ACKED' and result.get('sha256')==sha:f.unlink(missing_ok=True)
        except Exception:continue

def offload(engine,task,cfg,progress):
    """Return True only after the origin has validated and committed the result."""
    _,jid,cid,files,offset,duration,score=task
    from .context_v27 import EditorialSkip,check_review_moment
    minimum=engine.job_min_score(jid) if hasattr(engine,'job_min_score') else getattr(engine,'MIN_AUTO_SCORE',0)
    if score<minimum:raise EditorialSkip('Nota do trecho abaixo do mínimo atual.')
    if shutil.disk_usage(engine.DATA).free<MAX_SOURCE+MAX_RESULT+128*1024**2:return False
    root=engine.DATA/'remote-outgoing';root.mkdir(mode=0o700,exist_ok=True)
    p=root/cid;p.mkdir(mode=0o700,exist_ok=True)
    try:
        parent=engine.qry('SELECT url,platform FROM jobs WHERE id=?',(jid,),True)
        if not parent or parent['platform'] not in ('kick','twitch','youtube','tiktok'):return False
        from .clip_source import resolve_clip_source
        from .clip_series import source_position
        from .dynamic_layout import read_source_context
        stream=engine.qry('SELECT * FROM channel_streams WHERE job_id=? ORDER BY detected_at DESC LIMIT 1',(jid,),True)
        source=resolve_clip_source(stream,parent['url'],parent['platform'])
        camera=engine.qry('SELECT camera FROM layouts WHERE job_id=?',(jid,),True) or {}
        originals=[]
        for f in files:
            f=Path(f);st=f.stat()
            if f.is_symlink() or not f.resolve().is_relative_to((engine.DATA/'sessions'/jid).resolve()):return False
            originals.append({'path':str(f.resolve()),'size':st.st_size,'mtime_ns':st.st_mtime_ns})
        listing=p/'concat.txt'
        listing.write_text(''.join("file '"+x['path'].replace("'","'\\''")+"'\n" for x in originals),encoding='utf8')
        media=p/'source.mkv'
        progress(1,'Preparando original')
        r=subprocess.run(['ffmpeg','-v','error','-nostdin','-y','-f','concat','-safe','0','-i',str(listing),'-c','copy','-fs',str(MAX_SOURCE+1),str(media)],capture_output=True,timeout=100)
        if r.returncode or not media.is_file():return False
        if not 0<media.stat().st_size<=MAX_SOURCE or engine.check_media(media)<offset+duration-.5:
            from .render_queue_v28 import _append_render_event
            _append_render_event(engine,jid,'remote_render','source_limit',reason='Original excede limite ou janela incompleta')
            return False
        if any((Path(x['path']).stat().st_size,Path(x['path']).stat().st_mtime_ns)!=(x['size'],x['mtime_ns']) for x in originals):return False
        home=Path(os.environ.get('CORTALIVE_PUBLISHER_HOME',str(Path.home()/'.cortalive-publisher-local')))
        _,context=read_source_context(home,cid,files,offset,duration)
        ready,review=read_source_context(home,cid,files,offset,duration,full=True)
        if ready=='READY':check_review_moment(review,duration,score,minimum)
        meta=validated(dict(id=cid,sha256=digest(media),offset=offset,duration=duration,score=score,source_name=source['source_name'],platform=source['source_platform'],camera=camera.get('camera','auto'),context=context,opening_review=True))
        route='/api/hybrid/render/'+cid
        progress(2,'Enviando original à VPS')
        from urllib.error import URLError,HTTPError
        for attempt in range(3):
            try:
                with media.open('rb') as f:
                    s=json_request(cfg,route,f,{'Content-Type':'application/octet-stream','Content-Length':str(media.stat().st_size),'X-CortaLive-Render-Metadata':base64.urlsafe_b64encode(json.dumps(meta,ensure_ascii=False).encode()).decode()})
                break
            except (URLError,TimeoutError,OSError) as exc:
                if isinstance(exc,HTTPError) and exc.code not in (408,429,500,502,503,504):raise
                # The request may have reached the server. Check the same ID
                # before resending, so a timeout never creates a second render.
                try:
                    s=json_request(cfg,route)
                    if s.get('state') in ('RENDERING','DONE'):break
                except (URLError,TimeoutError,OSError):pass
                if attempt==2:raise
                time.sleep(5*(attempt+1))
        media.unlink(missing_ok=True)
        deadline=time.monotonic()+1250
        while s.get('state') in ('UPLOADING','RENDERING') and time.monotonic()<deadline:
            progress(min(95,max(3,int(s.get('progress',0)))),str(s.get('note','Renderizando na VPS'))[:100])
            time.sleep(3)
            try:s=json_request(cfg,route)
            except (URLError,TimeoutError,OSError) as exc:
                if isinstance(exc,HTTPError) and exc.code not in (408,429,500,502,503,504):raise
                if time.monotonic()>=deadline:raise
                time.sleep(5);continue
        if s.get('state')!='DONE':
            from .render_queue_v28 import _append_render_event
            code=str(s.get('error_code','REMOTE_NOT_COMPLETE'))
            _append_render_event(engine,jid,'remote_render','failed',reason=code if re.fullmatch('[A-Z_]{1,50}',code) else 'REMOTE_NOT_COMPLETE')
            return False
        if not SHA.fullmatch(str(s.get('sha256',''))) or type(s.get('size')) is not int or not 0<s['size']<=MAX_RESULT:return False
        stage=p/'result.mp4';progress(96,'Recebendo vídeo final')
        with request(cfg,route+'/video') as r,stage.open('wb') as f:
            remain=s['size']
            while remain:
                b=r.read(min(remain,256*1024))
                if not b:return False
                f.write(b);remain-=len(b)
            if r.read(1):return False
        from .clip_opening import checked_remote_opening
        trim=checked_remote_opening(s.get('opening_trim',0),duration)
        actual_start=offset+trim;actual_duration=duration-trim
        if digest(stage)!=s['sha256'] or abs(engine.check_media(stage)-actual_duration)>.6:return False
        from .layout_v3 import video_size
        if video_size(stage)!=(720,1280):return False
        pos,connection=source_position(engine.DATA/'sessions'/jid,files,actual_start)
        dest=engine.DATA/'clips';dest.mkdir(exist_ok=True);out=dest/(cid+'.mp4')
        with engine.LOCK:
            from publisher_local.export_registry import clip_deleted
            if clip_deleted(engine.DATA,cid):return False
            if engine.qry('SELECT id FROM clips WHERE id=?',(cid,),True):return True
            if out.exists():return False
            os.replace(stage,out)
            try:
                with contextlib.closing(engine.db()) as db,db:
                    db.execute('INSERT INTO clips (id,job_id,filename,title,score,duration,created,transcript,source_channel_id,source_name,source_platform,source_stream_id,source_date,sequence_start,sequence_connection,capture_accepted) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(cid,jid,out.name,str(s.get('title') or 'Trecho da live')[:160],round(score,1),round(engine.check_media(out),1),time.time(),str(s.get('transcript',''))[:10000],source['source_channel_id'],source['source_name'],source['source_platform'],source['source_stream_id'],source['source_date'],pos,connection,1))
                    db.execute('INSERT OR REPLACE INTO clip_originals VALUES(?,?)',(cid,json.dumps({'job_id':jid,'files':originals,'offset':actual_start,'duration':actual_duration})))
                    from .clip_variants import seed
                    seed(db,cid,jid)
            except BaseException:
                out.unlink(missing_ok=True);raise
        try:
            queue_receipt(engine,cid,s['sha256']);flush_receipts(engine,cfg)
        except OSError:pass
        progress(100,'Corte salvo')
        return True
    except Exception as exc:
        from .render_queue_v28 import _append_render_event
        _append_render_event(engine,jid,'remote_render','error',reason=type(exc).__name__)
        return False
    finally:shutil.rmtree(p,ignore_errors=True)

if __name__=='__main__':
    p=Path(sys.argv[1])
    try:child(p)
    except Exception as exc:
        code='DISK_RESERVE' if 'Reserva mínima de espaço' in str(exc) else 'RENDER_'+type(exc).__name__.upper()
        write_json(p/'status.json',{'state':'FAILED','note':'Reserva de disco insuficiente' if code=='DISK_RESERVE' else 'Falha na edição remota','error_code':code})
        raise SystemExit(1)
