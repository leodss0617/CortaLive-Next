"""Apple catalog discovery: return only public track metadata, never preview media."""
from collections import OrderedDict, deque
import json
import threading
import time
import unicodedata
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

SEARCH='https://itunes.apple.com/search'
MAX_BYTES=384*1024
MAX_RESULTS=15
BUDGET=15
WINDOW=60
TTL=180
_cache=OrderedDict()
_calls=deque()
_lock=threading.Lock()
_slots=threading.BoundedSemaphore(2)

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def _download(url):
    request=Request(url, headers={'Accept':'application/json','User-Agent':'CortaLive-Studio/2.8'})
    with build_opener(NoRedirect).open(request, timeout=5) as response:
        raw=response.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES:raise ValueError('Resposta grande demais')
    return raw

def _label(value,n):
    return ' '.join(value.split())[:n] if isinstance(value,str) else ''

def _official(value,ident):
    if not isinstance(value,str) or len(value)>1200 or any(ord(c)<33 or ord(c)==127 for c in value) or chr(92) in value:
        return False
    try:
        u=urlsplit(value)
        if u.scheme!='https' or u.netloc!='music.apple.com' or u.fragment:
            return False
        parts=u.path.strip('/').split('/')
        if len(parts) not in (3,4) or parts[0]!='br':return False
        if parts[1]=='song':return parts[-1]==ident
        if parts[1]=='album':
            return parts[-1].isdigit() and parse_qs(u.query,max_num_fields=20).get('i')==[ident]
    except ValueError:
        pass
    return False

def parse(raw):
    data=json.loads(raw)
    rows=data.get('results') if isinstance(data,dict) else None
    if not isinstance(rows,list):raise ValueError('Resposta inesperada')
    found=[]
    used=set()
    for r in rows[:MAX_RESULTS]:
        if not isinstance(r,dict) or r.get('kind')!='song' or r.get('wrapperType')!='track':continue
        ident=r.get('trackId')
        if type(ident) is not int or not 0<ident<10**18:continue
        ident=str(ident)
        if ident in used or not _official(r.get('trackViewUrl'),ident):continue
        title,source=_label(r.get('trackName'),160),_label(r.get('artistName'),120)
        if not title or not source:continue
        used.add(ident)
        found.append({'id':ident,'title':title,'source':source,'url':'https://music.apple.com/br/song/'+ident})
    return found

def handle(h):
    if h.headers.get('Sec-Fetch-Site')=='cross-site':return h.out(403,{'error':'Abra o Studio dentro do CortaLive'})
    try:
        if len(h.path)>1024:raise ValueError()
        args=parse_qs(urlsplit(h.path).query, max_num_fields=4, keep_blank_values=True, encoding='utf-8', errors='strict')
        vals=args.get('q',[])
        if len(vals)!=1 or any(ord(c)<32 or 127<=ord(c)<=159 for c in vals[0]):raise ValueError()
        term=' '.join(unicodedata.normalize('NFC',vals[0]).split())
        if not 2<=len(term)<=100:raise ValueError()
    except (ValueError,UnicodeError):
        return h.out(400,{'error':'Digite entre 2 e 100 caracteres'})
    key=term.casefold()
    now=time.monotonic()
    with _lock:
        cached=_cache.get(key)
        if cached and cached[0]>now:
            _cache.move_to_end(key)
            return h.out(200,{'items':cached[1]})
        while _calls and now-_calls[0]>=WINDOW:_calls.popleft()
        if len(_calls)>=BUDGET or not _slots.acquire(blocking=False):
            return h.out(429,{'error':'Muitas buscas. Aguarde um pouco e tente de novo.'})
        _calls.append(now)
    try:
        items=parse(_download(SEARCH+'?'+urlencode({'term':term,'country':'BR','media':'music','entity':'song','limit':MAX_RESULTS,'lang':'pt_br'})))
        with _lock:
            _cache[key]=(time.monotonic()+TTL,items)
            _cache.move_to_end(key)
            while len(_cache)>48:_cache.popitem(last=False)
        return h.out(200,{'items':items})
    except HTTPError as err:
        err.close()
        if err.code==429:return h.out(429,{'error':'A Apple limitou as buscas. Aguarde e tente novamente.'})
        return h.out(503,{'error':'Catálogo da Apple indisponível agora.'})
    except (ValueError,OSError,UnicodeError,EOFError):
        return h.out(503,{'error':'Catálogo da Apple indisponível agora.'})
    finally:
        _slots.release()
