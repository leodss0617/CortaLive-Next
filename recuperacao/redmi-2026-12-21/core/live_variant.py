"""Read-only relay of the public, unencrypted variants of the active Kick live."""
import contextlib
import re
import secrets
import sqlite3
import threading
import time
from collections import OrderedDict
from urllib.error import HTTPError
from urllib.parse import urljoin,urlsplit
from urllib.request import Request,build_opener,HTTPRedirectHandler

LEVELS={'160p':(284,160,400000),'360p':(640,360,950000),'480p':(854,480,1700000),
        '720p60':(1280,720,4000000),'1080p60':(1920,1080,8000000)}
MIME='application/vnd.apple.mpegurl'
SRC=re.compile(r'https://(?:www\.)?kick\.com/([a-zA-Z0-9_-]{1,25})/?')
HOST=re.compile(r'(?:[a-z0-9-]+\.)+(?:playlist|hls)\.live-video\.net')
URI=re.compile(r'(u-[a-f0-9]{24})\.ts')
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*a,**kw):return None
OPENER=build_opener(NoRedirect())

def valid_media(raw,ext):
    try:
        u=urlsplit(raw)
        return (len(raw)<7000 and u.scheme=='https' and u.username is None and u.password is None
          and u.port in (None,443) and bool(HOST.fullmatch(u.hostname or ''))
          and u.path.endswith('.'+ext) and not u.fragment)
    except (ValueError,TypeError):return False

def master(levels):
    lines=['#EXTM3U','#EXT-X-VERSION:3']
    for key,(w,h,bw) in LEVELS.items():
        if key in levels:lines.extend((f'#EXT-X-STREAM-INF:BANDWIDTH={bw},RESOLUTION={w}x{h}',f'q-{key}.m3u8'))
    if len(lines)==2:raise ValueError('No rendition')
    return ('\n'.join(lines)+'\n').encode()

def rewrite(raw,url,safe_ref):
    lines=raw.splitlines()
    if not lines or lines[0]!='#EXTM3U' or len(lines)>500:raise ValueError('Not a media playlist')
    if any(line.startswith(('#EXT-X-KEY','#EXT-X-SESSION-KEY','#EXT-X-MAP','#EXT-X-BYTERANGE',
                           '#EXT-X-STREAM-INF','#EXT-X-GAP')) for line in lines):
        raise ValueError('Only clear full TS segments are supported')
    out=['#EXTM3U']; count=0; pending=False
    for line in lines[1:]:
        if not line:continue
        if not line.startswith('#'):
            dest=urljoin(url,line)
            if not pending or not valid_media(dest,'ts'):raise ValueError('Invalid segment')
            out.append(safe_ref(dest));pending=False;count+=1
        elif line.startswith('#EXTINF:'):
            m=re.fullmatch(r'#EXTINF:([0-9]{1,2}(?:\.[0-9]{1,12})?),.*',line)
            if not m or pending or not 0<float(m[1])<=30:raise ValueError('Invalid duration')
            out.append(f'#EXTINF:{m[1]},');pending=True
        elif line in ('#EXT-X-DISCONTINUITY','#EXT-X-ENDLIST','#EXT-X-INDEPENDENT-SEGMENTS'):
            out.append(line)
        elif re.fullmatch(r'#EXT-X-(?:VERSION|MEDIA-SEQUENCE|TARGETDURATION|DISCONTINUITY-SEQUENCE):[0-9]{1,16}',line):
            out.append(line)
    if not count or pending:raise ValueError('No complete segments')
    return ('\n'.join(out)+'\n').encode()

class Relay:
    def __init__(self,base):
        self.base=base
        self.lock=threading.RLock()
        self.resolving=threading.Lock()
        self.levels={}
        self.refs=OrderedDict()
        self.ids={}
    def active(self,job):
        with contextlib.closing(sqlite3.connect((self.base/'next.sqlite3').as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
            row=db.execute("SELECT url FROM jobs WHERE id=? AND platform='kick' AND state IN ('CAPTURING','RECONNECTING') AND stop=0",(job,)).fetchone()
        if not row:return None
        m=SRC.fullmatch(row[0])
        return 'https://kick.com/'+m[1] if m else None
    def discover(self,slug):
        with self.resolving:
            now=time.monotonic()
            self.levels={k:v for k,v in self.levels.items() if now<v[0]}
            if slug in self.levels:return self.levels[slug][1]
            if len(self.levels)>=12:raise ValueError('too many sources')
            import streamlink
            client=streamlink.Streamlink()
            client.set_option('http-timeout',6)
            result={}
            try:
                for k,v in client.streams(slug).items():
                    if k in LEVELS and valid_media(getattr(v,'url',''),'m3u8'):result[k]=v.url
            except (streamlink.StreamlinkError,OSError):pass
            self.levels[slug]=(now+(30 if result else 5),result)
            return result
    def ref(self,job,source):
        with self.lock:
            now=time.monotonic(); key=(job,source); name=self.ids.get(key)
            if name and name in self.refs:
                self.refs.move_to_end(name)
            else:
                name='u-'+secrets.token_hex(12);self.ids[key]=name
            self.refs[name]=(job,source,now+55)
            while len(self.refs)>400:
                r,(j,u,_)=self.refs.popitem(last=False)
                self.ids.pop((j,u),None)
            return name+'.ts'
    def open(self,url,ext):
        if not valid_media(url,ext):raise ValueError('Invalid CDN')
        return OPENER.open(Request(url,headers={'User-Agent':'Mozilla/5.0','Accept-Encoding':'identity'}),timeout=8)
    def handle(self,h,job,asset,max_block):
        slug=self.active(job)
        if not slug:return h.reply(404)
        m=URI.fullmatch(asset)
        if m:
            with self.lock:
                entry=self.refs.get(m[1])
            if not entry or entry[0]!=job or time.monotonic()>=entry[2]:return h.reply(404)
            with self.open(entry[1],'ts') as r:
                limit=min(max_block,5*1024*1024)
                data=r.read(limit+1)
                if not 0<len(data)<=limit or data[:1]!=b'G' or len(data)%188:
                    raise ValueError('Invalid clear TS segment')
                return h.reply(200,data,'video/mp2t')
        available=self.discover(slug)
        if asset=='qualities.m3u8':return h.reply(200,master(available),MIME)
        variant=asset[2:-5]
        url=available.get(variant)
        if not url:return h.reply(404)
        with self.open(url,'m3u8') as upstream:
            return h.reply(200,rewrite(upstream.read(65537).decode('utf-8'),url,lambda u:self.ref(job,u)),MIME)

