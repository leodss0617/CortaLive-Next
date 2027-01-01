import base64, hashlib, hmac, json, os, re, secrets, stat, subprocess, tempfile, time, threading
from pathlib import Path
from urllib.parse import urlencode, urlsplit, parse_qs
from urllib.error import HTTPError

BASE='http://127.0.0.1:8766'
PREFIX='/api/kick/oauth/'
REDIRECT=BASE+PREFIX+'callback'
AUTH='https://id.kick.com/oauth/authorize'
TOKEN='https://id.kick.com/oauth/token'
PROFILE='https://api.kick.com/public/v1/users'
CHANNELS='https://api.kick.com/public/v1/channels'
CHAT='https://api.kick.com/public/v1/chat'
POPULAR='https://api.kick.com/public/v1/livestreams?limit=16&language=pt'
CHAT_SCOPES=frozenset({'channel:read','chat:write'})
MAX=65536

def http_json(url,wire=None,headers=None):
    if url not in (TOKEN,PROFILE,CHAT,POPULAR) and not re.fullmatch(re.escape(CHANNELS)+r'\?slug=[a-z0-9_-]{1,25}(?:&slug=[a-z0-9_-]{1,25}){0,11}',url) and not re.fullmatch(re.escape(PROFILE)+r'\?id=[0-9]{1,19}(?:&id=[0-9]{1,19}){0,11}',url):raise ValueError('endpoint')
    # Send headers and bodies through stdin, never in process arguments or logs.
    def quoted(value):
        return json.dumps(value,ensure_ascii=False)
    lines=[]
    for key,value in (headers or {}).items():
        if not re.fullmatch(r'[A-Za-z0-9-]+',key) or not re.fullmatch(r'[ -~]*',value):raise ValueError('header')
        lines.append('header = '+quoted(key+': '+value))
    if wire is not None:
        if wire.startswith(b'@') or len(wire)>MAX:raise ValueError('request body')
        lines.append('data-binary = '+quoted(wire.decode('utf-8')))
    try:
        result=subprocess.run(['curl','--disable','--silent','--show-error','--max-time','12','--max-filesize',str(MAX),'--proto','=https','--write-out','\n%{http_code}','--config','-','--url',url],input=('\n'.join(lines)+'\n').encode('utf-8'),capture_output=True,timeout=14)
    except subprocess.TimeoutExpired:
        raise OSError('Kick transport timeout') from None
    if result.returncode:raise OSError('Kick transport failed')
    raw,sep,code=result.stdout.rpartition(b'\n')
    if not sep or not re.fullmatch(rb'[1-5][0-9]{2}',code) or len(raw)>MAX:raise ValueError('response')
    status=int(code)
    if not 200<=status<300:raise HTTPError(url,status,'Kick HTTP response',None,None)
    value=json.loads(raw)
    if not isinstance(value,dict):raise ValueError('response')
    return value

def settings(data):
    path=Path(data)/'kick-oauth.local'
    try:
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,'r',encoding='ascii') as f:
            info=os.fstat(f.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o077 or info.st_size>2048:return None
            lines=f.read(2049).splitlines()
        if len(lines)!=2 or not all(re.fullmatch(r'[A-Za-z0-9._~+/\-=]{8,512}', v) for v in lines):return None
        return tuple(lines)
    except (OSError,UnicodeError):return None

def token_value(token):
    return isinstance(token,str) and bool(re.fullmatch(r'[\x21-\x7e]{8,4096}',token))

def scope_value(value):
    return frozenset(value.replace(',',' ').split()) if isinstance(value,str) else frozenset()

def load_saved(data,client):
    try:
        fd=os.open(Path(data)/'kick-session.local',os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,'rb') as f:
            info=os.fstat(f.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o077 or info.st_size>8192:return None
            doc=json.loads(f.read(8193))
        if not isinstance(doc,dict) or doc.get('client')!=client or not token_value(doc.get('refresh')):return None
        name=doc.get('name')
        if not isinstance(name,str) or not name.strip() or len(name)>100:return None
        return name,doc['refresh'],scope_value(doc.get('scope'))
    except (OSError,ValueError,TypeError):return None

def save_local(data,client,name,refresh,scopes):
    path=Path(data)/'kick-session.local'
    if not token_value(refresh):
        path.unlink(missing_ok=True)
        return False
    fd,temp=tempfile.mkstemp(prefix='.kick-session-',dir=data)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f:
            json.dump({'client':client,'name':name,'refresh':refresh,'scope':' '.join(sorted(scopes))},f)
            f.flush();os.fsync(f.fileno())
        os.replace(temp,path)
    finally:
        Path(temp).unlink(missing_ok=True)
    return True

class Session:
    def __init__(self,clock=time.monotonic,request=http_json):
        self.lock=threading.Lock()
        self.clock,self.request=clock,request
        self.pending=self.account=self.error=None
        self.generation=0
        self.last_send=None
        self.sending=False
        self.refresh_lock=threading.Lock()
        self.refresh_after=0

    def restore(self,cfg,data):
        if not cfg:return
        with self.refresh_lock:
            with self.lock:
                if self.pending and self.clock()<self.pending[2]:return
                if self.account and self.clock()<self.account[1]:return
                if self.clock()<self.refresh_after:return
                saved=load_saved(data,cfg[0])
                if not saved:return
                generation=self.generation
                self.refresh_after=self.clock()+30
            name,old_refresh,old_scopes=saved
            try:
                wire=urlencode(dict(grant_type='refresh_token',client_id=cfg[0],client_secret=cfg[1],refresh_token=old_refresh)).encode('ascii')
                tokens=self.request(TOKEN,wire,{'Content-Type':'application/x-www-form-urlencoded'})
                token=tokens['access_token']
                if not token_value(token):raise ValueError('token')
                granted=(scope_value(tokens['scope'])&old_scopes) if 'scope' in tokens else old_scopes
                refresh=tokens.get('refresh_token',old_refresh)
                if not token_value(refresh):raise ValueError('refresh')
                expiry=max(1,min(3600,int(tokens.get('expires_in',3600))))
                with self.lock:
                    if self.generation!=generation:return
                    self.account=(name,self.clock()+expiry,token,granted)
                    self.error=None
                    try:save_local(data,cfg[0],name,refresh,granted)
                    except OSError:self.error='Conta conectada, mas não foi possível guardar a sessão.'
            except (OSError,ValueError,KeyError,IndexError,TypeError):
                with self.lock:
                    if self.generation==generation:self.error='Não consegui renovar a sessão da Kick. Confira a conexão ou autorize de novo.'

    def status(self):
        with self.lock:
            if self.account and self.clock()>=self.account[1]:self.account=None
            return {'name':self.account[0] if self.account else None,'connected':self.account is not None,'chat_enabled':bool(self.account and CHAT_SCOPES<=self.account[3]),'error':self.error}
    def begin(self,cfg,chat=False):
        state,verifier=secrets.token_urlsafe(32),secrets.token_urlsafe(48)
        challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode('ascii')).digest()).decode('ascii').rstrip('=')
        with self.lock:
            self.generation+=1
            self.pending=(state,verifier,self.clock()+300,self.generation)
            self.error=None
        return AUTH+'?'+urlencode(dict(client_id=cfg[0],response_type='code',redirect_uri=REDIRECT,scope='user:read channel:read chat:write' if chat else 'user:read',state=state,code_challenge=challenge,code_challenge_method='S256'))
    def finish(self,cfg,data,storage=None):
        def value(key):
            v=data.get(key,[])
            return v[0] if len(v)==1 else ''
        state=value('state')
        with self.lock:
            p=self.pending
            if not p or self.clock()>=p[2] or not re.fullmatch(r'[A-Za-z0-9_-]{43}',state) or not hmac.compare_digest(p[0],state):
                return 'Não foi possível confirmar a autorização. Volte ao CortaLive e tente de novo.'
            self.pending=None
        try:
            if value('error'):raise ValueError('cancel')
            authcode=value('code')
            if not re.fullmatch(r'[\x21-\x7e]{1,1500}',authcode):raise ValueError('code')
            wire=urlencode(dict(grant_type='authorization_code',client_id=cfg[0],client_secret=cfg[1],redirect_uri=REDIRECT,code_verifier=p[1],code=authcode)).encode('ascii')
            tokens=self.request(TOKEN,wire,{'Content-Type':'application/x-www-form-urlencoded'})
            token=tokens['access_token']
            if not isinstance(token,str) or not re.fullmatch(r'[\x21-\x7e]{8,4096}',token):raise ValueError('token')
            body=self.request(PROFILE,None,{'Authorization':'Bearer '+token,'Accept':'application/json'})
            identity=body['data'][0]
            name=identity['name']
            if not isinstance(name,str) or not name.strip() or len(name)>100:raise ValueError('name')
            expiry=max(1,min(3600,int(tokens.get('expires_in',3600))))
            with self.lock:
                if self.generation!=p[3]:return 'Esta tentativa foi substituída no CortaLive.'
                granted=tokens.get('scope','')
                scopes=frozenset(granted.replace(',',' ').split()) if isinstance(granted,str) else frozenset()
                self.account=(name,self.clock()+expiry,token,scopes)
                self.error=None
                if storage is not None:
                    try:save_local(storage,cfg[0],name,tokens.get('refresh_token'),scopes)
                    except OSError:self.error='Conta conectada, mas não foi possível guardar a sessão.'
            return 'Conta conectada. Feche esta aba para voltar ao CortaLive.'
        except (OSError,ValueError,KeyError,IndexError,TypeError):
            with self.lock:
                if self.generation==p[3]:self.error='A Kick não confirmou a conexão. Faça uma nova tentativa.'
            return 'Não foi possível conectar. Volte ao CortaLive.'
    def send_chat(self,slug,message,automatic=False,expected_account=None):
        slug=slug.strip().lower() if isinstance(slug,str) else ''
        message=message.strip() if isinstance(message,str) else ''
        if not re.fullmatch(r'[a-z0-9_-]{1,25}',slug) or not 1<=len(message)<=500:
            return 400,{'error':'Informe o nome do canal e uma mensagem de até 500 caracteres.'}
        if automatic:
            from .kick_auto import SAFE_MESSAGES
            if message not in SAFE_MESSAGES:return 400,{'error':'Mensagem automática não permitida.'}
        with self.lock:
            a=self.account
            if automatic and (not a or a[0]!=expected_account):return 403,{'error':'Conta automática diferente.'}
            if not a or self.clock()>=a[1] or not CHAT_SCOPES<=a[3]:
                return 403,{'error':'Autorize a leitura do canal e a escrita no chat da Kick primeiro.'}
            if self.sending or (self.last_send is not None and self.clock()-self.last_send<3):
                return 429,{'error':'Aguarde alguns segundos antes de enviar de novo.'}
            self.sending=True
            self.last_send=self.clock()
        try:
            headers={'Authorization':'Bearer '+a[2],'Accept':'application/json'}
            result=self.request(CHANNELS+'?'+urlencode({'slug':slug}),None,headers)
            channels=result.get('data',[])
            ch=next((x for x in channels if isinstance(x,dict) and x.get('slug')==slug),None) if isinstance(channels,list) else None
            broadcaster=ch.get('broadcaster_user_id') if ch else None
            if type(broadcaster) is not int or broadcaster<=0:
                return 404,{'error':'Não achei esse canal na Kick. Confira o nome.'}
            if automatic and (not isinstance(ch.get('stream'),dict) or ch['stream'].get('is_live') is not True):
                return 409,{'error':'Canal não está ao vivo.'}
            with self.lock:
                if self.account is not a or self.clock()>=a[1]:return 409,{'error':'A conta mudou. Confira a conexão e o canal.'}
            payload=json.dumps({'broadcaster_user_id':broadcaster,'content':message,'type':'user'},ensure_ascii=False).encode()
            result=self.request(CHAT,payload,{**headers,'Content-Type':'application/json'})
            sent=result.get('data')
            if isinstance(sent,dict) and sent.get('is_sent') is True:
                return 200,{'sent':True,'channel':slug}
            return 502,{'error':'A Kick não confirmou o envio. Confira o chat antes de tentar de novo.'}
        except HTTPError as e:
            code=e.code
            if code in (401,403):
                return 403,{'error':'A Kick recusou o envio. Confira a autorização e as regras do canal.'}
            if code==429:return 429,{'error':'A Kick pediu para esperar antes de enviar outra mensagem.'}
            return 502,{'error':'A Kick não confirmou o envio. Confira o chat antes de tentar de novo.'}
        except (OSError,ValueError,TypeError):
            return 502,{'error':'A Kick não confirmou o envio. Confira o chat antes de tentar de novo.'}
        finally:
            with self.lock:self.sending=False

    def disconnect(self,data=None):
        with self.lock:
            if data is not None: (Path(data)/'kick-session.local').unlink(missing_ok=True)
            self.generation+=1
            self.pending=self.account=self.error=None
            self.refresh_after=0

session=Session()

class PopularFeed:
    def __init__(self,request=http_json,clock=time.monotonic):
        self.request,self.clock=request,clock
        self.lock=threading.Lock()
        self.client=None
        self.items=[]
        self.next_at=0
        self.token=None
        self.expires=0
        self.entries={}
        self.profiles={}
    def headers(self,cfg,now):
        if self.client!=cfg[0]:
            self.client=cfg[0];self.items=[];self.token=None;self.next_at=0
            self.entries.clear();self.profiles.clear()
        if not self.token or now>=self.expires:
            payload=urlencode(dict(client_id=cfg[0],client_secret=cfg[1],grant_type='client_credentials')).encode('ascii')
            obj=self.request(TOKEN,payload,{'Content-Type':'application/x-www-form-urlencoded'})
            token=obj.get('access_token')
            if not token_value(token):raise ValueError('app token')
            self.token=token;self.expires=now+max(15,min(3600,int(obj.get('expires_in',60))-15))
        return {'Authorization':'Bearer '+self.token,'Accept':'application/json'}
    def channels(self,cfg,slugs):
        with self.lock:
            now=self.clock()
            headers=self.headers(cfg,now)
            self.entries={k:v for k,v in self.entries.items() if v[0]>now}
            missing=[k for k in slugs if k not in self.entries]
            if missing:
                obj=self.request(CHANNELS+'?'+urlencode([('slug',k) for k in missing]),None,headers)
                if not isinstance(obj.get('data'),list):raise ValueError('channel list')
                found={}
                for row in obj['data'][:24]:
                    if not isinstance(row,dict) or row.get('slug') not in missing:continue
                    slug=row['slug']; uid=row.get('broadcaster_user_id')
                    if type(uid) is int and 0<uid<10**19:
                        found[slug]=(uid,isinstance(row.get('stream'),dict) and row['stream'].get('is_live') is True)
                for k in missing:self.entries[k]=(now+60,found.get(k))
                while len(self.entries)>60:self.entries.pop(next(iter(self.entries)))
            meta=[(k,self.entries[k][1]) for k in slugs if k in self.entries and self.entries[k][1]]
            self.profiles={k:v for k,v in self.profiles.items() if v[0]>now}
            ids=list(dict.fromkeys(uid for _,(uid,_) in meta if uid not in self.profiles))
            if ids:
                try:
                    obj=self.request(PROFILE+'?'+urlencode([('id',i) for i in ids]),None,headers)
                    rows=obj.get('data',[])
                    for row in rows[:24] if isinstance(rows,list) else []:
                        if not isinstance(row,dict) or row.get('user_id') not in ids:continue
                        name=row.get('name')
                        pic=row.get('profile_picture')
                        if not isinstance(pic,str) or len(pic)>512 or not re.fullmatch(r'https://files\.kick\.com/images/[A-Za-z0-9_./-]+',pic):pic=None
                        self.profiles[row['user_id']]=(now+3600,name[:70] if isinstance(name,str) else '',pic)
                except (OSError,ValueError,TypeError):pass
                for uid in ids:self.profiles.setdefault(uid,(now+120,'',None))
                while len(self.profiles)>80:self.profiles.pop(next(iter(self.profiles)))
            return [dict(slug=k,live=online,name=self.profiles.get(uid,(0,'',None))[1] or k,
                         avatar=self.profiles.get(uid,(0,'',None))[2]) for k,(uid,online) in meta]
    def get(self,cfg):
        with self.lock:
            now=self.clock()
            if self.client==cfg[0] and now<self.next_at:return self.items
            try:
                headers=self.headers(cfg,now)
                obj=self.request(POPULAR,None,headers)
                if not isinstance(obj.get('data'),list):raise ValueError('live list')
                rows=[]
                for r in obj['data'][:50]:
                    if not isinstance(r,dict):continue
                    # Kick exposes stream language, not creator nationality. Never fall back to a global list.
                    language=r.get('language')
                    if not isinstance(language,str) or language.strip().lower().replace('_','-') not in ('pt','pt-br'):continue
                    slug=r.get('slug')
                    n=r.get('viewer_count')
                    if not isinstance(slug,str) or not re.fullmatch(r'[a-z0-9_-]{1,25}',slug) or type(n) is not int or n<1:continue
                    avatar=r.get('profile_picture')
                    if not isinstance(avatar,str) or len(avatar)>512 or not re.fullmatch(r'https://files\.kick\.com/images/[a-zA-Z0-9_./-]+',avatar):avatar=None
                    rows.append((n,slug,avatar))
                seen=set()
                self.items=[]
                for _,slug,avatar in sorted(rows,key=lambda r:(-r[0],r[1])):
                    if slug in seen:continue
                    seen.add(slug);self.items.append(dict(slug=slug,avatar=avatar))
                    if len(self.items)==12:break
                self.next_at=now+75
                return self.items
            except (OSError,ValueError,TypeError):
                self.token=None;self.next_at=0
                raise

popular=PopularFeed()

def watch_public(h,path):
    if not local(h) or not h.auth():return h.out(401,{'error':'Abra o CortaLive para assistir.'})
    m=re.fullmatch(r'/api/kick/oauth/watch/([a-z0-9_-]{1,25})/(qualities\.m3u8|q-(?:160p|360p|480p|720p60|1080p60)\.m3u8|u-[a-f0-9]{24}\.ts)',path)
    if not m:return h.out(404,{'error':'Formato de vídeo indisponível.'})
    from . import phone_direct
    return phone_direct.serve_popular(h,*m.groups())

def local(h):
    return h.client_address[0]=='127.0.0.1' and h.headers.get('Host')=='127.0.0.1:8766'

def browser_reply(h,message):
    # All possible messages are static, no credential or provider input is reflected.
    body=('<!doctype html><html lang="pt-BR"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>CortaLive</title><h1>CortaLive</h1><p>'+message+'</p></html>').encode()
    h.send_response(200)
    h.send_header('Content-Type','text/html; charset=utf-8')
    h.send_header('Cache-Control','no-store')
    h.send_header('Referrer-Policy','no-referrer')
    h.send_header('Content-Security-Policy',"default-src 'none'; base-uri 'none'; frame-ancestors 'none'")
    h.send_header('X-Content-Type-Options','nosniff')
    h.send_header('Content-Length',str(len(body)))
    h.end_headers()
    h.wfile.write(body)

def handle(h,data,endpoint,method,body=None):
    if not local(h):return h.out(403,{'error':'Login disponível só no CortaLive deste Redmi.'})
    cfg=settings(data)
    if method=='GET' and endpoint=='callback':
        if not cfg:return browser_reply(h,'O login ainda não foi configurado.')
        try:
            params=parse_qs(urlsplit(h.path).query,max_num_fields=12,keep_blank_values=True)
        except ValueError:
            params={}
        return browser_reply(h,session.finish(cfg,params,data))
    if not h.auth():return h.out(401,{'error':'Não autenticado'})
    if endpoint=='auto':
        from . import kick_auto
        if method=='GET':return h.out(200,kick_auto.public(data))
        if method!='POST' or h.headers.get('Origin')!=BASE or h.headers.get_content_type()!='application/json':
            return h.out(403,{'error':'Abra o CortaLive para configurar.'})
        return h.out(*kick_auto.configure(data,body,session.status()))
    if method=='GET' and endpoint=='channels':
        if not cfg:return h.out(409,{'error':'A integração com a Kick não está configurada.'})
        try:
            fields=parse_qs(urlsplit(h.path).query,max_num_fields=12,keep_blank_values=True)
            slugs=list(dict.fromkeys(fields.get('slug',[])))
            if set(fields)!={'slug'} or not 1<=len(slugs)<=12 or not all(re.fullmatch(r'[a-z0-9_-]{1,25}',v) for v in slugs):raise ValueError()
        except ValueError:return h.out(400,{'error':'Informe o @ ou o link do canal da Kick.'})
        try:return h.out(200,{'channels':popular.channels(cfg,slugs)})
        except (OSError,ValueError,TypeError):return h.out(503,{'error':'Não consegui consultar a Kick agora.'})
    if method=='GET' and endpoint=='popular':
        if not cfg:return h.out(409,{'error':'A integração com a Kick ainda não está configurada neste Redmi.'})
        try:return h.out(200,{'channels':popular.get(cfg)})
        except (OSError,ValueError,TypeError):return h.out(503,{'error':'Não consegui carregar as lives da Kick agora.'})
    if method=='GET' and endpoint=='status':
        session.restore(cfg,data)
        return h.out(200,dict(session.status(),configured=cfg is not None))
    if method=='POST' and endpoint in ('start','disconnect','chat'):
        if h.headers.get('Origin')!=BASE or h.headers.get_content_type()!='application/json':
            return h.out(403,{'error':'Abra o login pelo próprio CortaLive.'})
        if not cfg:return h.out(409,{'error':'O cadastro da Kick ainda não foi configurado neste Redmi.'})
        if endpoint=='chat':
            if not isinstance(body,dict) or set(body)!={'channel','message'}:
                return h.out(400,{'error':'Informe o canal e a mensagem.'})
            session.restore(cfg,data)
            return h.out(*session.send_chat(body['channel'],body['message']))
        if body!={} and (endpoint!='start' or body!={'chat':True}):
            return h.out(400,{'error':'Opção inválida.'})
        if endpoint=='disconnect':
            try:session.disconnect(data)
            except OSError:return h.out(500,{'error':'Não consegui apagar a sessão da Kick neste Redmi.'})
            return h.out(200,{'ok':True})
        return h.out(200,{'url':session.begin(cfg,chat=body.get('chat') is True)})
    return h.out(404,{'error':'Opção indisponível'})
