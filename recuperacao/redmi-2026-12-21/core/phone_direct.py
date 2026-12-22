"""Authenticated app playback from the public CDN, without the VPS media hop."""
import re
from pathlib import Path
from urllib.error import URLError
from http.client import HTTPException
from .live_variant import Relay,SRC

class DirectRelay(Relay):
    def active(self,job):
        from .vps_control import active_live_url
        url=active_live_url(job)
        match=SRC.fullmatch(url) if url else None
        return 'https://kick.com/'+match[1] if match else None

class Reply:
    def __init__(self,handler):self.h=handler
    def reply(self,status,data=b'',mime='text/plain; charset=utf-8'):
        h=self.h
        h.send_response(status);h.send_header('Content-Type',mime)
        h.send_header('Cache-Control','private, no-store')
        h.send_header('X-Content-Type-Options','nosniff')
        h.send_header('Content-Length',str(len(data)));h.end_headers()
        if data:h.wfile.write(data)

DIRECT=DirectRelay(Path.home())
def serve(h,job,asset):
    try:return DIRECT.handle(Reply(h),job,asset,5*1024*1024)
    except (URLError,HTTPException,TypeError,ValueError,KeyError):
        return h.out(503,{'error':'Rota direta da Kick temporariamente indisponível.'})
    except (BrokenPipeError,ConnectionResetError,TimeoutError):
        h.close_connection=True

class PublicRelay(Relay):
    def active(self,slug):
        return 'https://kick.com/'+slug if re.fullmatch(r'[a-z0-9_-]{1,25}',slug) else None

PUBLIC=PublicRelay(Path.home())
import threading
PUBLIC_SLOTS=threading.BoundedSemaphore(4)

def serve_popular(h,slug,asset):
    if not PUBLIC_SLOTS.acquire(blocking=False):return h.out(429,{'error':'O player está ocupado.'})
    try:return PUBLIC.handle(Reply(h),slug,asset,5*1024*1024)
    except (BrokenPipeError,ConnectionResetError,TimeoutError):h.close_connection=True
    except (URLError,HTTPException,TypeError,ValueError,KeyError,ImportError):
        return h.out(503,{'error':'A reprodução está indisponível agora.'})
    finally:PUBLIC_SLOTS.release()
