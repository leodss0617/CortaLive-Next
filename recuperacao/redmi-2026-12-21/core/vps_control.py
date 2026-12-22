"""Receiver-only phone: remote capture controls, local library and player."""
import json,re,threading,time
from urllib.error import HTTPError
from .remote_render import client_config,json_request
_CAPTURE_ACTIONS=re.compile(r'/api/(?:jobs/[a-f0-9]{32}/(?:pause|resume|stop|restart|mark|min-score)|channels/[a-f0-9]{32}/(?:pause|resume|stop|rename|edit|remove|min-score))')
_lock=threading.Lock()
_cached={}
_stamp=0.
_root=None

def capture_route(path):
    return path in ('/api/jobs','/api/channels') or bool(_CAPTURE_ACTIONS.fullmatch(path))

def relay(h,path,data):
    if h.client_address[0] not in ('127.0.0.1','::1'):
        return h.out(403,{'error':'Controle da VPS só pelo aplicativo local'})
    cfg=client_config()
    if not cfg:return h.out(409,{'error':'VPS não pareada. A gravação local continua desativada.'})
    from .remote_render import request
    try:
        with request(cfg,path,json.dumps(data).encode(),{'Content-Type':'application/json'},timeout=110 if path=='/api/storage-cleanup' else None) as r:
            body=json.loads(r.read(65536))
            return h.out(r.status,body)
    except HTTPError as e:
        if path=='/api/storage-cleanup':
            try:
                detail=json.loads(e.read(8192)).get('error')
                if isinstance(detail,str):return h.out(e.code,{'error':detail[:220]})
            except (ValueError,AttributeError):pass
        return h.out(e.code,{'error':'A VPS não aceitou o comando.'})
    except Exception:
        return h.out(503,{'error':'Sem confirmação da VPS. Confira o estado antes de reenviar.'})

def poll(root):
    global _cached,_stamp,_root
    with _lock:_root=root
    while (root/'vps-receiver-only.enabled').is_file():
        try:
            cfg=client_config()
            data=json_request(cfg,'/api/vps-inbox/control') if cfg else {}
            remote={k:data[k] for k in ('jobs','channels','marks','active_captures','render','max_streams','channel_detection') if k in data}
            remote['engine_online']=data.get('engine_online') is True
            with _lock:_cached=remote;_stamp=time.monotonic()
        except Exception:
            with _lock:_cached=dict(_cached,engine_online=False)
        time.sleep(6)

def status(local):
    from .vps_receive import delivery_snapshot,local_receipt
    with _lock:remote=dict(_cached);stamp=_stamp;root=_root
    if time.monotonic()-stamp>20:remote['engine_online']=False
    remote.setdefault('channels',[])
    remote.setdefault('jobs',[])
    remote.setdefault('active_captures',0)
    result=(remote.get('render') or {}).get('last_result') or {}
    delivery=delivery_snapshot(root)
    delivery['last_saved_here']=result.get('state')=='saved' and local_receipt(root,result.get('clip_id'))
    remote.update(execution_origin='vps',delivery=delivery)
    return dict(local,**remote)

def storage_preview(h):
    if h.client_address[0] not in ('127.0.0.1','::1'):
        return h.out(403,{'error':'Consulta da VPS só pelo aplicativo local'})
    cfg=client_config()
    if not cfg:return h.out(409,{'error':'VPS não pareada.'})
    try:
        data=json_request(cfg,'/api/storage-preview')
        if not isinstance(data,dict) or data.get('origin')!='vps':
            return h.out(503,{'error':'A VPS ainda não oferece os números de armazenamento deste painel.'})
        return h.out(200,data)
    except Exception:
        return h.out(503,{'error':'Não consegui consultar o armazenamento da VPS.'})


def raw_storage(h,path,data=None):
    if h.client_address[0] not in ('127.0.0.1','::1'):
        return h.out(403,{'error':'Consulta da VPS só pelo aplicativo local'})
    if not re.fullmatch(r'/api/storage-raw/[a-f0-9]{32}',path):
        return h.out(404,{'error':'Gravação não encontrada.'})
    cfg=client_config()
    if not cfg:return h.out(409,{'error':'VPS não pareada.'})
    from .remote_render import request
    try:
        wire=None if data is None else json.dumps(data).encode()
        headers={} if wire is None else {'Content-Type':'application/json'}
        with request(cfg,path,wire,headers,timeout=110) as response:
            result=json.loads(response.read(16384))
            if not isinstance(result,dict):raise ValueError('Resposta inválida')
            return h.out(response.status,result)
    except HTTPError as exc:
        try:
            detail=json.loads(exc.read(8192)).get('error')
            if isinstance(detail,str):return h.out(exc.code,{'error':detail[:220]})
        except (ValueError,AttributeError):pass
        return h.out(exc.code,{'error':'A VPS não aceitou a operação.'})
    except Exception:
        return h.out(503,{'error':'Sem confirmação da VPS. Atualize a prévia antes de repetir.'})

def active_live_url(job_id):
    """Use only the current paired engine's active job snapshot."""
    with _lock:
        if time.monotonic()-_stamp>28 or not _cached.get('engine_online'):
            return None
        for job in _cached.get('jobs',[]):
            if job.get('id')==job_id and job.get('platform')=='kick' and job.get('state') in ('CAPTURING','RECONNECTING') and not job.get('stop'):
                return job.get('url')
    return None
