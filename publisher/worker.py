"""Independent, opt-in publisher. Never writes the CortaLive database or video files."""
import argparse
import contextlib
import datetime
import fcntl
import getpass
import hashlib
import json
import os
import re
import sqlite3
import time
import uuid
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.parse import urlsplit

SOURCE=Path.home()/'.cortalive-termux'
HOME=Path.home()/'.cortalive-publisher'
MAX_BYTES=95_000_000
MIN_SCORE=86
INTERVAL=3600
DAILY_LIMIT=3
POLL=600
STATUS_INTERVAL=7200

def gql_string(value):
    return json.dumps(str(value),ensure_ascii=True)

def buffer_query(key, query):
    req=Request('https://api.buffer.com', data=json.dumps({'query':query}).encode(),
                headers={'Content-Type':'application/json','Authorization':'Bearer '+key},method='POST')
    with urlopen(req,timeout=35) as response:
        result=json.load(response)
    if result.get('errors') or not isinstance(result.get('data'),dict):
        raise RuntimeError('API do Buffer recusou ou não confirmou a operação')
    return result['data']

class Buffer:
    def __init__(self,key,channel):
        self.key,self.channel=key,channel
    def check(self):
        data=buffer_query(self.key,'query { channel(input:{id:'+gql_string(self.channel)+'}) { id name displayName service isQueuePaused } }')
        row=data['channel']
        if row['id']!=self.channel or row['service'].lower()!='tiktok':
            raise RuntimeError('Canal não é TikTok')
        if row['isQueuePaused']:
            raise RuntimeError('Fila pausada no Buffer')
        return row
    def create(self,caption,url):
        query=('mutation { createPost(input:{channelId:'+gql_string(self.channel)+
               ',text:'+gql_string(caption)+',schedulingType:automatic,mode:addToQueue,assets:[{video:{url:'+
               gql_string(url)+'}}]}) { ... on PostActionSuccess {post{id status dueAt channelId schedulingType}} ... on MutationError {message} } }')
        row=buffer_query(self.key,query)['createPost']
        if not row.get('post',{}).get('id'):
            raise RuntimeError('Buffer não confirmou criação; verificar painel antes de reenviar')
        post=row['post']
        if post.get('channelId')!=self.channel or post.get('schedulingType')!='automatic':
            raise RuntimeError('Destino ou modo de publicação não confirmado; conferir no Buffer')
        return post
    def status(self,post_id):
        return buffer_query(self.key,'query {post(input:{id:'+gql_string(post_id)+'}) {id status channelId}}')['post']

class Cloud:
    def __init__(self,config):
        import cloudinary
        import cloudinary.uploader
        self.api=cloudinary.uploader
        cloudinary.config(cloud_name=config['cloud_name'],api_key=config['cloud_key'],
                          api_secret=config['cloud_secret'],secure=True)
    def host(self,path,public_id):
        result=self.api.upload(str(path),resource_type='video',public_id=public_id,
                               overwrite=False,unique_filename=False,timeout=180)
        url=result['secure_url']
        parsed=urlsplit(url)
        if parsed.scheme!='https' or parsed.hostname!='res.cloudinary.com':
            raise RuntimeError('Endereço de mídia inesperado')
        return url
    def cleanup(self,public_id):
        result=self.api.destroy(public_id,resource_type='video',invalidate=True,timeout=35)
        return result.get('result') in ('ok','not found')

def open_source(source):
    db=sqlite3.connect((source/'next.sqlite3').resolve().as_uri()+'?mode=ro',uri=True,timeout=5)
    db.row_factory=sqlite3.Row
    return db

def clip_path(source,filename):
    root=(source/'clips').resolve()
    if not isinstance(filename,str) or Path(filename).name!=filename or not filename.lower().endswith('.mp4'):
        raise ValueError('Nome de vídeo inválido')
    path=root/filename
    if path.is_symlink() or not path.is_file() or path.resolve().parent!=root:
        raise ValueError('Vídeo indisponível')
    return path

def file_digest(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''):
            h.update(chunk)
    return h.hexdigest()

def caption_for(row):
    title=' '.join(str(row['title'] or 'Melhor momento da live').split())[:180]
    name=' '.join(str(row['source_name'] or '').split())[:70]
    tag=re.sub(r'[^a-zA-Z0-9_]','',name)
    return (title+(' — '+name if name else '')+('\n#'+tag if tag else '')+' #Clipes #Lives')[:400]

class Queue:
    def __init__(self,home,source=SOURCE):
        self.home,self.source=Path(home),Path(source)
        self.home.mkdir(mode=0o700,parents=True,exist_ok=True)
        self.db=sqlite3.connect(self.home/'publisher.sqlite3',timeout=8)
        self.db.row_factory=sqlite3.Row
        self.db.execute('''CREATE TABLE IF NOT EXISTS queue(
            clip_id TEXT PRIMARY KEY, source_id TEXT NOT NULL, filename TEXT NOT NULL,
            digest TEXT UNIQUE NOT NULL, caption TEXT NOT NULL, score REAL NOT NULL,
            created REAL NOT NULL, state TEXT NOT NULL, public_id TEXT UNIQUE NOT NULL,
            url TEXT, post_id TEXT UNIQUE, due_at TEXT, updated REAL NOT NULL,
            next_try REAL DEFAULT 0, note TEXT DEFAULT '', cleaned INTEGER DEFAULT 0,
            submitted REAL, authorization TEXT DEFAULT '', last_status REAL DEFAULT 0)''')
        columns={r[1] for r in self.db.execute('PRAGMA table_info(queue)')}
        for name,kind in [('submitted','REAL'),('authorization',"TEXT DEFAULT ''"),('last_status','REAL DEFAULT 0')]:
            if name not in columns:self.db.execute('ALTER TABLE queue ADD COLUMN '+name+' '+kind)
        self.db.commit()
    def rows(self):
        return self.db.execute('SELECT * FROM queue ORDER BY created DESC').fetchall()
    def scan(self,cfg):
        allowed=set(cfg.get('allowed_sources',[]))
        with contextlib.closing(open_source(self.source)) as src:
            rows=src.execute('''SELECT id,filename,title,score,duration,created,source_channel_id,source_name
                 FROM clips WHERE created>=? AND score>=? AND duration BETWEEN 89 AND 151
                 ORDER BY created DESC LIMIT 50''',(cfg['since'],MIN_SCORE)).fetchall()
        for row in rows:
            if self.db.execute('SELECT 1 FROM queue WHERE clip_id=?',(row['id'],)).fetchone():continue
            try:
                p=clip_path(self.source,row['filename'])
                stat=p.stat()
                if not 0<stat.st_size<=MAX_BYTES:continue
                digest=file_digest(p)
                if p.stat().st_mtime_ns!=stat.st_mtime_ns or p.stat().st_size!=stat.st_size:continue
            except (OSError,ValueError):continue
            state='READY' if row['source_channel_id'] in allowed and row['source_channel_id'] else 'REVIEW'
            self.db.execute('''INSERT OR IGNORE INTO queue(clip_id,source_id,filename,digest,caption,score,created,state,public_id,updated,authorization)
                 VALUES(?,?,?,?,?,?,?,?,?,?,?)''',(row['id'],row['source_channel_id'] or '',row['filename'],digest,
                 caption_for(row),row['score'],row['created'],state,'cortalive/'+uuid.uuid4().hex,time.time(),
                 'source' if state=='READY' else ''))
        self.db.commit()
    def update(self,clip_id,state,**fields):
        permitted={'url','post_id','due_at','next_try','note','cleaned','submitted','authorization','last_status'}
        if not set(fields)<=permitted:raise ValueError('Campo inválido')
        fields.update(state=state,updated=time.time())
        self.db.execute('UPDATE queue SET '+','.join(k+'=?' for k in fields)+' WHERE clip_id=?',
                        (*fields.values(),clip_id))
        self.db.commit()
    def recover(self):
        # If a process died between mutation and response, do not create a second post.
        self.db.execute("UPDATE queue SET state='HOLD',note='Conferir no Buffer; envio anterior sem confirmação' WHERE state='SUBMITTING'")
        self.db.execute("UPDATE queue SET state='READY',note='Retomar hospedagem com o mesmo ID' WHERE state='HOSTING'")
        self.db.commit()
    def sync(self,buffer,cloud):
        now=time.time()
        for row in self.db.execute("SELECT * FROM queue WHERE state='SCHEDULED' AND last_status<=? LIMIT 5",(now-STATUS_INTERVAL,)).fetchall():
            if row['due_at']:
                try:
                    if datetime.datetime.fromisoformat(row['due_at'].replace('Z','+00:00')).timestamp()>now:continue
                except (ValueError,TypeError):pass
            self.update(row['clip_id'],'SCHEDULED',last_status=now)
            try:remote=buffer.status(row['post_id'])
            except Exception:continue
            if remote.get('id')!=row['post_id'] or remote.get('channelId')!=buffer.channel:continue
            if remote.get('status')=='sent':
                self.update(row['clip_id'],'PUBLISHED',note='Confirmado pelo Buffer')
            elif remote.get('status') in ('error','draft','needs_approval'):
                self.update(row['clip_id'],'HOLD',note='Verificar situação no Buffer')
        for row in self.db.execute("SELECT * FROM queue WHERE state='PUBLISHED' AND cleaned=0 LIMIT 3").fetchall():
            try:
                if cloud.cleanup(row['public_id']):self.update(row['clip_id'],'PUBLISHED',cleaned=1)
            except Exception:pass
    def tick(self,cfg,buffer,cloud):
        if not cfg.get('enabled'):return
        self.sync(buffer,cloud)
        now=time.time()
        # Do not compete with a known active rendering job.
        with contextlib.closing(open_source(self.source)) as src:
            if src.execute("SELECT 1 FROM jobs WHERE state IN ('ANALYZING','RENDERING') LIMIT 1").fetchone():return
        # Count each attempted publication once, regardless of status updates or cleanup.
        attempts=self.db.execute("SELECT COUNT(*),MAX(submitted) FROM queue WHERE submitted>=?",(now-86400,)).fetchone()
        if attempts[0]>=DAILY_LIMIT or (attempts[1] and now-attempts[1]<INTERVAL):return
        if self.db.execute("SELECT COUNT(*) FROM queue WHERE state='SCHEDULED'").fetchone()[0]>=5:return
        if self.db.execute("SELECT 1 FROM queue WHERE state='HOLD' LIMIT 1").fetchone():return
        candidates=self.db.execute("SELECT * FROM queue WHERE state='READY' AND next_try<=? ORDER BY score DESC,created ASC LIMIT 20",(now,)).fetchall()
        row=next((x for x in candidates if x['authorization']=='manual' or (x['authorization']=='source' and x['source_id'] in cfg.get('allowed_sources',[]))),None)
        if not row:return
        ident=row['clip_id']
        def authorized():
            current=read_config(self.home)
            return (current.get('enabled') and current.get('channel')==cfg.get('channel')
                    and (row['authorization']=='manual' or
                         (row['authorization']=='source' and row['source_id'] in current.get('allowed_sources',[]))))
        if not authorized():return
        try:
            path=clip_path(self.source,row['filename'])
            if path.stat().st_size>MAX_BYTES or file_digest(path)!=row['digest']:
                self.update(ident,'INVALID',note='Arquivo alterado ou acima do limite; conferir')
                return
        except (OSError,ValueError):
            self.update(ident,'INVALID',note='Arquivo original indisponível')
            return
        try:
            buffer.check()
        except Exception:
            self.update(ident,'READY',next_try=now+POLL,note='Aguardando conexão ou autorização')
            return
        if not authorized():return
        try:
            if not row['url']:
                self.update(ident,'HOSTING')
                url=cloud.host(path,row['public_id'])
                self.update(ident,'READY',url=url)
            else:url=row['url']
        except Exception:
            self.update(ident,'READY',next_try=now+POLL,note='Aguardando hospedagem; nova tentativa automática')
            return
        # Reload activation immediately before external mutation.
        if not authorized():return
        self.update(ident,'SUBMITTING',submitted=time.time())
        try:
            post=buffer.create(row['caption'],url)
            self.update(ident,'SCHEDULED',post_id=post['id'],due_at=post.get('dueAt'),note='Agendado no Buffer')
        except Exception:
            self.update(ident,'HOLD',note='Envio sem confirmação; conferir no Buffer antes de reenviar')

def read_config(home):
    p=home/'config.json'
    if not p.exists():return {'enabled':False,'since':time.time(),'allowed_sources':[]}
    if p.is_symlink() or p.stat().st_mode & 0o077:raise ValueError('Configuração deve ser privada (chmod 600)')
    return json.loads(p.read_text(encoding='utf-8'))

def save_config(home,cfg):
    tmp=home/('.config-'+uuid.uuid4().hex)
    fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'w',encoding='utf-8') as f:
        json.dump(cfg,f,ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp,home/'config.json')

@contextlib.contextmanager
def lock(home):
    with (home/'worker.lock').open('a') as f:
        fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield

def setup(home):
    old=read_config(home)
    if old.get('buffer_key'):raise ValueError('Configuração existente; não substitua uma conta com publicações pendentes.')
    key=getpass.getpass('Chave API do Buffer (não aparece na tela): ').strip()
    orgs=buffer_query(key,'query {account{organizations{id name}}}')['account']['organizations']
    channels=[]
    for org in orgs:
        channels.extend(buffer_query(key,'query {channels(input:{organizationId:'+gql_string(org['id'])+'}){id name displayName service}}')['channels'])
    options=[c for c in channels if c['service'].lower()=='tiktok']
    for i,c in enumerate(options,1):print(i,c['name'],c['displayName'])
    if not options:raise ValueError('Conecte primeiro o TikTok ao Buffer.')
    choice=int(input('Número da conta TikTok: '))
    if not 1<=choice<=len(options):raise ValueError('Conta inválida')
    c=options[choice-1]
    print('A hospedagem Cloudinary usa um endereço público do MP4 até a postagem. Use somente conteúdo autorizado.')
    if input('Digite AUTORIZO para aceitar a transferência de vídeos aprovados: ').strip()!='AUTORIZO':return
    cfg={'buffer_key':key,'channel':c['id'],'channel_name':c['name'],
         'cloud_name':input('Cloud name: ').strip(),'cloud_key':getpass.getpass('Cloudinary API key: ').strip(),
         'cloud_secret':getpass.getpass('Cloudinary API secret: ').strip(),
         'enabled':False,'since':time.time(),'allowed_sources':[]}
    if not all(cfg[k] for k in ('buffer_key','cloud_name','cloud_key','cloud_secret')):raise ValueError('Credenciais incompletas')
    Buffer(key,c['id']).check()
    Cloud(cfg)
    save_config(home,cfg)
    print('Conta configurada. Publicação permanece DESATIVADA.')

def main():
    os.umask(0o077)
    parser=argparse.ArgumentParser(description='CortaLive Publisher — módulo independente')
    parser.add_argument('command',choices=['setup','scan','status','sources','allow-source','deny-source','approve','enable','disable','run','once','skip','reconcile'])
    parser.add_argument('identifier',nargs='?')
    parser.add_argument('--post-id')
    args=parser.parse_args()
    q=Queue(HOME,SOURCE)
    cfg=read_config(HOME)
    if args.command=='setup':
        with lock(HOME):setup(HOME)
        return
    if args.command=='status':
        print('Publicação:', 'ATIVA' if cfg.get('enabled') else 'DESATIVADA')
        for row in q.rows():print(row['clip_id'],row['state'],row['score'],row['caption'],row['note'])
        return
    if args.command=='sources':
        with contextlib.closing(open_source(SOURCE)) as src:
            for row in src.execute("SELECT DISTINCT source_channel_id,source_name FROM clips WHERE source_channel_id!=''"):print(*row)
        return
    if args.command=='allow-source':
        if not cfg.get('buffer_key') or not args.identifier:raise ValueError('Configure a conta e informe um ID de origem.')
        with contextlib.closing(open_source(SOURCE)) as src:
            if not src.execute('SELECT 1 FROM clips WHERE source_channel_id=? LIMIT 1',(args.identifier,)).fetchone():raise ValueError('Origem desconhecida')
        if input('Tem autorização para republicar os vídeos desta origem, inclusive futuros clipes? Digite AUTORIZO: ')!='AUTORIZO':return
        cfg['allowed_sources']=sorted(set(cfg.get('allowed_sources',[]))|{args.identifier})
        save_config(HOME,cfg);return
    if args.command=='deny-source':
        cfg['allowed_sources']=[x for x in cfg.get('allowed_sources',[]) if x!=args.identifier]
        save_config(HOME,cfg)
        q.db.execute("UPDATE queue SET state='REVIEW',authorization='' WHERE source_id=? AND state='READY' AND authorization='source'",(args.identifier,))
        q.db.commit();return
    if args.command=='approve':
        if not cfg.get('buffer_key'):raise ValueError('Configure a conta primeiro')
        if not args.identifier:raise ValueError('Informe o ID do clipe')
        row=q.db.execute("SELECT * FROM queue WHERE clip_id=? AND state='REVIEW'",(args.identifier,)).fetchone()
        if not row:raise ValueError('Clipe não está aguardando revisão')
        print(row['caption'])
        if input('Confirma direitos e envio público deste clipe à hospedagem e ao TikTok? Digite AUTORIZO: ')=='AUTORIZO':
            q.update(row['clip_id'],'READY',authorization='manual')
        return
    if args.command in ('skip','reconcile'):
        with lock(HOME):
            row=q.db.execute("SELECT * FROM queue WHERE clip_id=? AND state='HOLD'",(args.identifier,)).fetchone()
            if not row:raise ValueError('Nenhum envio pendente de conferência para esse ID')
            if args.command=='reconcile':
                if not args.post_id:raise ValueError('Informe o ID do post confirmado no Buffer')
                remote=Buffer(cfg['buffer_key'],cfg['channel']).status(args.post_id)
                if remote.get('id')!=args.post_id or remote.get('channelId')!=cfg['channel']:raise ValueError('Post de outra conta')
                if input('Verificou que é exatamente o mesmo vídeo? Digite CONFIRMO: ')=='CONFIRMO':
                    q.update(row['clip_id'],'SCHEDULED',post_id=args.post_id,note='Vinculado após conferência')
            elif input('Ignorar sem repostar nem apagar a mídia hospedada? Digite IGNORAR: ')=='IGNORAR':
                q.update(row['clip_id'],'SKIPPED',note='Ignorado após conferência')
        return
    if args.command in ('enable','disable'):
        if args.command=='enable':
            if not cfg.get('buffer_key'):raise ValueError('Configure a conta primeiro')
            if input('Ativar agendamento de clipes autorizados em @'+cfg['channel_name']+'? Digite ATIVAR: ')!='ATIVAR':return
        cfg['enabled']=args.command=='enable'
        save_config(HOME,cfg);return
    if args.command=='scan':
        with lock(HOME):
            if not (HOME/'config.json').exists():save_config(HOME,cfg)
            q.scan(cfg)
        return
    with lock(HOME):
        q.recover()
        while True:
            if (HOME/'stop.request').exists():break
            try:
                cfg=read_config(HOME)
                if not (HOME/'config.json').exists():save_config(HOME,cfg)
                q.scan(cfg)
                if cfg.get('enabled'):q.tick(cfg,Buffer(cfg['buffer_key'],cfg['channel']),Cloud(cfg))
                if (HOME/'stop.request').exists():break
            except Exception as exc:
                print('Publisher aguardando:',type(exc).__name__,flush=True)
            if args.command=='once':break
            for _ in range(POLL//2):
                if (HOME/'stop.request').exists():return
                time.sleep(2)

if __name__=='__main__':
    main()
