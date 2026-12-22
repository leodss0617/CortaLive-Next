"""Phone relay. Called after authenticating the local CortaLive session."""
import re
import threading
from urllib.error import HTTPError
from http.client import HTTPException

VARIANTS=r'(?:qualities\.m3u8|q-(?:160p|360p|480p|720p60|1080p60)\.m3u8|u-[a-f0-9]{24}\.ts)'
ROUTE=re.compile(r'/api/live-source/[a-f0-9]{32}/(?:index\.m3u8|[0-9]{1,14}\.ts|(?:direct/)?'+VARIANTS+')')
SLOTS=threading.BoundedSemaphore(4)
def relay(h,path,get_config=None,request=None):
    if h.client_address[0]!='127.0.0.1' or h.headers.get('Host')!='127.0.0.1:8766':
        return h.out(403,{'error':'A reprodução original está disponível somente no app.'})
    if not ROUTE.fullmatch(path):
        return h.out(404,{'error':'Live indisponível.'})
    if get_config is None:
        from .remote_render import client_config as get_config,request
    cfg=get_config()
    if not cfg:
        return h.out(409,{'error':'VPS não pareada.'})
    if not SLOTS.acquire(blocking=False):
        return h.out(429,{'error':'Muitas prévias ativas.'})
    manifest=path.endswith('.m3u8')
    mime='application/vnd.apple.mpegurl' if manifest else 'video/mp2t'
    committed=False
    try:
        split=path.split('/')
        if len(split)==6 and split[-2]=='direct':
            from .phone_direct import serve
            return serve(h,split[3],split[5])
        with request(cfg,path,timeout=13) as r:
            size=int(r.headers['Content-Length'])
            if r.headers['Content-Type'].split(';',1)[0]!=mime or not 0<size<=(16384 if manifest else 32*1024*1024):
                raise ValueError('media response mismatch')
            h.send_response(200)
            h.send_header('Content-Type',mime);h.send_header('Content-Length',str(size))
            h.send_header('Cache-Control','private, no-store');h.send_header('X-Content-Type-Options','nosniff')
            committed=True;h.end_headers()
            while size>0:
                block=r.read(min(size,128*1024))
                if not block:
                    h.close_connection=True;break
                h.wfile.write(block);size-=len(block)
    except HTTPError as e:
        if not committed:
            e.close();return h.out(e.code if e.code in (404,429,503) else 503,{'error':'Qualidade original indisponível agora.'})
    except (OSError,TypeError,KeyError,ValueError,HTTPException):
        if not committed:return h.out(503,{'error':'Sem sinal do player da VPS.'})
        h.close_connection=True
    finally:SLOTS.release()

