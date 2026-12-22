"""One optional VPS render slot. Original quality, authenticated media transfer.

A remote result is temporary and never registered in the VPS publishing gallery.
Only the originating engine commits the clip ID, with the original source manifest.
"""
from __future__ import annotations
import base64,contextlib,hashlib,hmac,json,math,os,re,shutil,signal,subprocess,sys,threading,time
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
    if not _slot.acquire(False):return handler.out(503,{'error':'Vaga remota ocupada'})
    launched=False
    try:
        from .heavy_work import available_ram_kb
        from . import render_queue_v28 as q
        if q.snapshot()['current']['kind'] or (available_ram_kb() or 0)<640*1024 or not disk_ready(engine.DATA,size):
            return handler.out(503,{'error':'Recursos indisponíveis'})
        cleanup(engine)
        if p.exists():shutil.rmtree(p)
        p.mkdir(mode=0o700)
        write_json(p/'meta.json',meta);write_json(p/'status.json',{'state':'UPLOADING','progress':0})
        handler.connection.settimeout(30)
        remain=size;sha=hashlib.sha256()
        with (p/'source.mkv').open('xb') as f:
            while remain:
                block=handler.rfile.read(min(remain,256*1024))
                if not block:raise ValueError('Upload incompleto')
                f.write(block);sha.update(block);remain-=len(block)
        if not hmac.compare_digest(sha.hexdigest(),meta['sha256']):raise ValueError('Hash inválido')
        write_json(p/'status.json',{'state':'RENDERING','progress':1,'note':'Preparando VPS'})
        threading.Thread(target=run_remote,args=(engine,p),daemon=True,name='remote-render-slot').start();launched=True
        return handler.out(202,{'state':'RENDERING','progress':1})
    except (OSError,ValueError):
        if p.is_dir():write_json(p/'status.json',{'state':'FAILED','note':'Upload inválido'})
        return handler.out(400,{'error':'Upload inválido'})
    finally:
        if not launched:_slot.release()

def run_remote(engine,p):
    from .heavy_work import heavy_work_slot
    proc=None
    try:
        with heavy_work_slot(engine.DATA/'heavy-work.lock',blocking=False,min_available_kb=640*1024,resource_mode=engine.RESOURCE_MODE):
            env=dict(os.environ,CORTALIVE_DATA=str(p/'isolated'),CORTALIVE_PUBLISHER_HOME=str(p/'isolated'/'publisher'))
            proc=subprocess.Popen([sys.executable,'-B','-m','core.remote_render',str(p)],cwd=ROOT,env=env,start_new_session=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            try:code=proc.wait(timeout=1200)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid,signal.SIGKILL);proc.wait();raise RuntimeError('Tempo limite')
            if code or read_json(p/'status.json').get('state')!='DONE':raise RuntimeError('Renderização remota falhou')
    except Exception as exc:
        previous=read_json(p/'status.json')
        if previous.get('state')!='FAILED':
            code='RESOURCE_BUSY' if isinstance(exc,BlockingIOError) else 'REMOTE_RENDER_FAILED'
            write_json(p/'status.json',{'state':'FAILED','note':'Renderização remota adiada' if code=='RESOURCE_BUSY' else 'Falha na renderização remota','error_code':code})
    finally:
        (p/'source.mkv').unlink(missing_ok=True)
        shutil.rmtree(p/'isolated',ignore_errors=True)
        _slot.release()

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
                              opening_enabled=meta['opening_review'],output_window=window)
    if result!=cid:raise RuntimeError('Renderização incompleta')
    trim=checked_remote_opening(window.get('opening_trim',0),meta['duration'])
    row=engine.qry('SELECT * FROM clips WHERE id=?',(cid,),True)
    media=engine.DATA/'clips'/row['filename']
    if not 0<media.stat().st_size<=MAX_RESULT or abs(row['duration']-(meta['duration']-trim))>.6:raise ValueError('Duração final inválida')
    os.replace(media,p/'result.mp4')
    write_json(p/'status.json',{'state':'DONE','progress':100,'sha256':digest(p/'result.mp4'),'size':(p/'result.mp4').stat().st_size,'duration':row['duration'],'title':row['title'],'transcript':row['transcript'],'opening_trim':trim})

def client_config():
    if (Path(os.environ.get('CORTALIVE_DATA',str(Path.home()/'.cortalive-termux')))/'storage-cleanup-release-hold').is_file():return None
    from publisher_local.hybrid_client import load_config
    cfg=load_config(Path(os.environ.get('CORTALIVE_PUBLISHER_HOME',str(Path.home()/'.cortalive-publisher-local'))))
    return cfg if cfg.get('enabled') and cfg.get('media_consent') else None

def request(cfg,path,data=None,headers=None,*,timeout=None):
    h={'Authorization':'Bearer '+cfg['token'],'X-CortaLive-Hybrid-Protocol':'1','X-CortaLive-Media-Consent':'yes'}
    h.update(headers or {})
    return _opener.open(Request(cfg['endpoint']+path,data=data,headers=h),timeout=timeout if timeout is not None else (180 if data is not None and hasattr(data,'read') else 45))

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

def cancel_remote(cfg,cid):
    if not ID.fullmatch(cid):raise ValueError('Identidade inválida')
    path='/api/hybrid/render/'+cid+'/cancel'
    h={'Authorization':'Bearer '+cfg['token'],'X-CortaLive-Hybrid-Protocol':'1','X-CortaLive-Media-Consent':'yes'}
    with _opener.open(Request(cfg['endpoint']+path,data=b'',headers=h),timeout=4) as response:
        result=json.loads(response.read(65536))
        return response.status==200 and result.get('quiescent') is True and result.get('state') in ('CANCELLED','DONE','ACKED','DELETED')

def offload(engine,task,cfg,progress,cancel_event=None):
    """Return True only after the origin has validated and committed the result."""
    _,jid,cid,files,offset,duration,score=task
    stopped=lambda: cancel_event is not None and cancel_event.is_set()
    if stopped():return False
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
        if stopped() or r.returncode or not media.is_file():return False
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
            if stopped():return False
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
                if cancel_event is not None:
                    if cancel_event.wait(5*(attempt+1)):return False
                else:time.sleep(5*(attempt+1))
        media.unlink(missing_ok=True)
        deadline=time.monotonic()+1250
        while s.get('state') in ('UPLOADING','RENDERING') and time.monotonic()<deadline:
            progress(min(95,max(3,int(s.get('progress',0)))),str(s.get('note','Renderizando na VPS'))[:100])
            if cancel_event is not None:
                if cancel_event.wait(3):return False
            else:time.sleep(3)
            try:s=json_request(cfg,route)
            except (URLError,TimeoutError,OSError) as exc:
                if isinstance(exc,HTTPError) and exc.code not in (408,429,500,502,503,504):raise
                if time.monotonic()>=deadline:raise
                time.sleep(5);continue
        if stopped():return False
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
                if stopped():return False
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
            if stopped():return False
            from publisher_local.export_registry import clip_deleted
            if clip_deleted(engine.DATA,cid):return False
            if engine.qry('SELECT id FROM clips WHERE id=?',(cid,),True):return True
            if out.exists():return False
            os.replace(stage,out)
            try:
                with contextlib.closing(engine.db()) as db,db:
                    db.execute('INSERT INTO clips (id,job_id,filename,title,score,duration,created,transcript,source_channel_id,source_name,source_platform,source_stream_id,source_date,sequence_start,sequence_connection,capture_accepted) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(cid,jid,out.name,str(s.get('title') or 'Trecho da live')[:160],round(score,1),round(engine.check_media(out),1),time.time(),str(s.get('transcript',''))[:10000],source['source_channel_id'],source['source_name'],source['source_platform'],source['source_stream_id'],source['source_date'],pos,connection,1))
                    db.execute('INSERT OR REPLACE INTO clip_originals VALUES(?,?)',(cid,json.dumps({'job_id':jid,'files':originals,'offset':actual_start,'duration':actual_duration})))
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
