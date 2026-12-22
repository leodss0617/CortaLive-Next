"""Offer only newly generated cloud clips to the paired phone."""
import hashlib,hmac,math,os,re,stat,threading
from urllib.parse import parse_qs,urlsplit
LIMIT=384*1024*1024
VIDEO=re.compile(r'/api/vps-inbox/([a-f0-9]{32})/video')
CLIP=re.compile(r'/api/vps-inbox/([a-f0-9]{32})/manifest')
_lock=threading.Lock()
_signatures={}

def cutoff(data):
    try:return float((data/'vps-inbox-since').read_text().strip())
    except (OSError,ValueError):return None

def legacy_ids(base):
    try:
        rows=(base/'vps-legacy-hybrid-ids').read_text().splitlines()
        if 0<len(rows)<=25 and all(re.fullmatch('[a-f0-9]{32}',x) for x in rows):
            return tuple(sorted(set(rows)))
    except (OSError,UnicodeError):
        pass
    return ()

def legacy_file(cid,filename):
    return bool(re.fullmatch('hybrid-'+cid+r'-[a-f0-9]{12}\.mp4',filename))

def legacy_inventory(engine):
    ids=legacy_ids(engine.DATA)
    if not ids:return []
    rows=engine.qry("""SELECT id,job_id,filename,title,duration,source_name,source_platform,created,source_date
      FROM clips WHERE capture_accepted=1 AND source_platform='hybrid' AND id IN ("""+','.join('?' for _ in ids)+') ORDER BY created DESC,id DESC',ids)
    return [dict(r,source_platform='legacy-hybrid') for r in rows if legacy_file(r['id'],r['filename'])]

_NATIVE="""SELECT id,job_id,filename,title,duration,source_name,source_platform,created,source_date,c.score AS score,
    EXISTS(SELECT 1 FROM clip_originals story_o WHERE story_o.clip_id=c.id AND
    CASE WHEN json_valid(story_o.manifest) THEN json_type(story_o.manifest,'$.single_story')='true' ELSE 0 END) AS native_single_story
    FROM clips c WHERE c.created>=? AND c.capture_accepted=1
    AND c.source_platform IN ('kick','twitch','youtube','tiktok')
    AND EXISTS(SELECT 1 FROM clip_originals o WHERE o.clip_id=c.id)"""
PAGE_LIMIT=100

def inventory(engine,since):
    return legacy_inventory(engine)+engine.qry(_NATIVE+' ORDER BY c.created DESC, c.id DESC LIMIT 100',(since,))

def inbox_page(engine,since,query):
    params=parse_qs(query,keep_blank_values=True,max_num_fields=2)
    cursor=()
    if params:
        if set(params)!={'after','id'} or any(len(v)!=1 for v in params.values()):
            raise ValueError('invalid cursor')
        after=float(params['after'][0]); ident=params['id'][0]
        if not math.isfinite(after) or after<since or not re.fullmatch(r'[a-f0-9]{32}',ident):
            raise ValueError('invalid cursor')
        cursor=(after,after,ident)
    extra=' AND (c.created>? OR (c.created=? AND c.id>?))' if cursor else ''
    rows=engine.qry(_NATIVE+extra+' ORDER BY c.created ASC,c.id ASC LIMIT 101',(since,)+cursor)
    native=rows[:PAGE_LIMIT]
    results=([] if cursor else legacy_inventory(engine))+native
    nxt={'after':repr(native[-1]['created']),'id':native[-1]['id']} if len(rows)>PAGE_LIMIT else None
    return {'version':2,'clips':[dict(id=c['id'],created=c['created']) for c in results],'next':nxt}

def lookup(engine,since,ident):
    hit=engine.qry(_NATIVE+' AND c.id=?',(since,ident),True)
    if hit is not None:return dict(hit)
    return next((c for c in legacy_inventory(engine) if c['id']==ident),None)

def file_manifest(base,row):
    cid=row['id']
    if not re.fullmatch('[a-f0-9]{32}',cid) or not (row['filename']==cid+'.mp4' or (row.get('source_platform')=='legacy-hybrid' and legacy_file(cid,row['filename']))):raise ValueError('invalid clip')
    p=base/'clips'/row['filename']
    with _lock:
        fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
        with os.fdopen(fd,'rb') as f:
            s=os.fstat(f.fileno())
            if not stat.S_ISREG(s.st_mode) or not 0<s.st_size<=LIMIT:raise ValueError('invalid size')
            key=(str(p),s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns)
            sha=_signatures.get(key)
            if sha is None:
                sha=hashlib.file_digest(f,'sha256').hexdigest()
                check=os.fstat(f.fileno())
                if (check.st_size,check.st_mtime_ns,check.st_ctime_ns)!=(s.st_size,s.st_mtime_ns,s.st_ctime_ns):
                    raise ValueError('changed clip')
                if len(_signatures)>100:_signatures.clear()
                _signatures[key]=sha
    meta=dict(row,sha256=sha,size=s.st_size)
    if meta.pop('native_single_story',0)==1:
        meta['single_story']=True
    score=meta.pop('score',None)
    if (row.get('source_platform')!='legacy-hybrid' and type(score) in (int,float)
            and math.isfinite(score) and 0<score<=100):
        meta['score']=float(score)
    return meta

def handle(h,engine,path):
    since=cutoff(engine.DATA)
    if since is None:return h.out(404,{'error':'Este motor não oferece saída VPS'})
    if not hmac.compare_digest(h.headers.get('Authorization','').encode(),('Bearer '+engine.KEY).encode()) or h.headers.get('X-CortaLive-Media-Consent')!='yes':
        return h.out(403,{'error':'Pareamento da VPS necessário'})
    if path=='/api/vps-inbox/control':
        from . import render_queue_v28
        from .live_blocks import read_summary
        q=engine.qry("SELECT * FROM jobs WHERE platform<>'hybrid' AND created>=? ORDER BY created DESC LIMIT 10",(since,))
        for job in q:
            layout=engine.qry('SELECT camera FROM layouts WHERE job_id=?',(job['id'],),True)
            job['camera']=(layout or {}).get('camera','auto')
            job['min_score']=engine.job_min_score(job['id'])
            job['manual']=not bool(engine.qry('SELECT channel_id FROM channel_streams WHERE job_id=?',(job['id'],),True))
            job['live_cycle']=read_summary(engine.DATA/'sessions'/job['id'])
        active=sum(j['state'] in engine.STATE_ACTIVE for j in q)
        snap=render_queue_v28.snapshot()
        if isinstance(snap.get('tasks'),list):snap['tasks']=snap['tasks'][:4]
        return h.out(200,{'channels':engine.channel_monitor().list(),'jobs':q,'marks':[],
            'active_captures':active,'render':snap,'max_streams':engine.MAX_STREAMS,'engine_online':True})
    if path=='/api/vps-inbox/page':
        try:return h.out(200,inbox_page(engine,since,urlsplit(h.path).query))
        except (ValueError,OverflowError):return h.out(400,{'error':'Página inválida'})
    if path=='/api/vps-inbox':
        return h.out(200,{'version':1,'clips':[dict(id=c['id'],created=c['created']) for c in inventory(engine,since)]})
    video=VIDEO.fullmatch(path)
    if video:
        item=next((c for c in legacy_inventory(engine) if c['id']==video[1]),None)
        if item is None:return h.out(404,{'error':'Clipe indisponível'})
        p=engine.DATA/'clips'/item['filename']
        try:_file_identity(p)
        except (OSError,ValueError):return h.out(409,{'error':'Arquivo ainda não confirmado'})
        return h.servefile(p,'video/mp4')
    m=CLIP.fullmatch(path)
    if not m:return h.out(404,{'error':'Rota inválida'})
    hit=lookup(engine,since,m[1])
    if hit is None:return h.out(404,{'error':'Clipe indisponível'})
    try:return h.out(200,file_manifest(engine.DATA,hit))
    except (OSError,ValueError):return h.out(409,{'error':'Arquivo ainda não confirmado'})

DELETE=re.compile(r'/api/vps-inbox/([a-f0-9]{32})/delete')

def _file_identity(p):
    s=p.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1:raise ValueError('Mídia não exclusiva')
    return s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns

def handle_delete(h,engine,path):
    """Delete only the exact verified VPS final. A durable receipt makes retries safe."""
    from contextlib import closing
    import sqlite3,time
    since=cutoff(engine.DATA)
    if since is None:return h.out(404,{'error':'Este motor não oferece saída VPS'})
    if not hmac.compare_digest(h.headers.get('Authorization','').encode(),('Bearer '+engine.KEY).encode()) or h.headers.get('X-CortaLive-Media-Consent')!='yes':
        return h.out(403,{'error':'Pareamento da VPS necessário'})
    m=DELETE.fullmatch(path)
    if not m:return h.out(404,{'error':'Rota inválida'})
    ident=m[1]
    try:
        if h.headers.get('Content-Type','').split(';')[0].strip().lower()!='application/json':raise ValueError()
        b=h.body()
        if set(b)!={'sha256','size'} or type(b['size']) is not int or not 0<b['size']<=LIMIT or not isinstance(b['sha256'],str) or not re.fullmatch(r'[a-f0-9]{64}',b['sha256']):raise ValueError()
    except (TypeError,ValueError,KeyError):
        return h.out(400,{'error':'Recibo local inválido'})
    sha,size=b['sha256'],b['size']; filename=ident+'.mp4'; p=engine.DATA/'clips'/filename
    ack={'ok':True,'clip_id':ident,'sha256':sha,'size':size,'state':'DELETED'}
    with engine.LOCK, closing(engine.db()) as c:
        try:
            c.execute("""CREATE TABLE IF NOT EXISTS vps_delete_receipts(
              clip_id TEXT PRIMARY KEY,sha256 TEXT NOT NULL,size INTEGER NOT NULL,
              dev INTEGER NOT NULL,inode INTEGER NOT NULL,mtime INTEGER NOT NULL,
              ctime INTEGER NOT NULL,done INTEGER NOT NULL DEFAULT 0,created REAL NOT NULL)""")
            c.commit()
            old=c.execute('SELECT * FROM vps_delete_receipts WHERE clip_id=?',(ident,)).fetchone()
            if old and (old['sha256']!=sha or old['size']!=size):
                return h.out(409,{'error':'Recibo não corresponde ao arquivo original'})
            row=c.execute("""SELECT c.id,c.filename FROM clips c WHERE c.id=? AND c.created>=?
              AND c.capture_accepted=1 AND c.source_platform IN ('kick','twitch','youtube','tiktok')
              AND EXISTS(SELECT 1 FROM clip_originals o WHERE o.clip_id=c.id)""",(ident,since)).fetchone()
            if not row and ident in legacy_ids(engine.DATA):
                candidate=c.execute("SELECT id,filename,source_platform FROM clips WHERE id=? AND capture_accepted=1 AND source_platform='hybrid'",(ident,)).fetchone()
                if candidate and legacy_file(ident,candidate['filename']):
                    row=dict(candidate,source_platform='legacy-hybrid')
                    filename=row['filename'];p=engine.DATA/'clips'/filename
            if old and old['done']:
                if ident in legacy_ids(engine.DATA) and any((engine.DATA/'clips').glob('hybrid-'+ident+'-*.mp4')):
                    return h.out(409,{'error':'Identidade voltou a aparecer; exclusão bloqueada'})
                if row or p.exists() or p.is_symlink():return h.out(409,{'error':'Identidade voltou a aparecer; exclusão bloqueada'})
                return h.out(200,ack)
            if not row:return h.out(404,{'error':'Clipe Via VPS não encontrado'})
            from pathlib import Path
            qpath=Path(os.environ.get('CORTALIVE_PUBLISHER_HOME',str(Path.home()/'.cortalive-publisher-local')))/'queue.sqlite3'
            if qpath.is_file():
                with closing(sqlite3.connect(qpath.resolve().as_uri()+'?mode=ro',uri=True,timeout=4)) as q:
                    if q.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='zernio_submissions'").fetchone() and q.execute("SELECT 1 FROM zernio_submissions WHERE clip_id=? AND state IN ('QUEUED','HOLD','SUBMITTED')",(ident,)).fetchone():
                        return h.out(409,{'error':'Publicação ainda pendente na VPS'})
            if row['filename']!=filename or c.execute('SELECT 1 FROM clips WHERE filename=? AND id<>?',(filename,ident)).fetchone():
                return h.out(409,{'error':'O arquivo não é exclusivo deste clipe'})
            if c.execute("SELECT 1 FROM clip_edits WHERE parent_id=? AND lower(state) NOT IN ('done','error','failed','cancelled','canceled')",(ident,)).fetchone():
                return h.out(409,{'error':'Clipe ainda em edição'})
            try: now=_file_identity(p)
            except FileNotFoundError:now=None
            if old:
                target=(old['dev'],old['inode'],size,old['mtime'],old['ctime'])
                if now is not None and now!=target:return h.out(409,{'error':'Mídia mudou desde a confirmação'})
            else:
                if now is None: return h.out(409,{'error':'Arquivo não encontrado para verificação'})
                manifest=file_manifest(engine.DATA,dict(row))
                if manifest['size']!=size or not hmac.compare_digest(manifest['sha256'],sha) or _file_identity(p)!=now:
                    return h.out(409,{'error':'Recibo não corresponde à mídia atual'})
                with c:c.execute('INSERT INTO vps_delete_receipts VALUES(?,?,?,?,?,?,?,0,?)',
                    (ident,sha,size,now[0],now[1],now[3],now[4],time.time()))
            if now is not None:
                if _file_identity(p)!=now:return h.out(409,{'error':'Mídia mudou, sem exclusão'})
                p.unlink()
            if p.exists() or p.is_symlink():return h.out(409,{'error':'Arquivo ainda presente'})
            fd=os.open(p.parent,os.O_RDONLY|os.O_DIRECTORY)
            try:os.fsync(fd)
            finally:os.close(fd)
            from publisher_local.export_registry import ensure_schema
            ensure_schema(c)
            with c:
                c.execute('INSERT OR IGNORE INTO cortalive_clip_tombstones VALUES(?,?)',(ident,time.time()))
                c.execute('DELETE FROM clips WHERE id=? AND filename=?',(ident,filename))
                c.execute('UPDATE vps_delete_receipts SET done=1 WHERE clip_id=?',(ident,))
            return h.out(200,ack)
        except (ValueError,PermissionError):
            return h.out(409,{'error':'Não foi possível confirmar a identidade da mídia'})
        except (OSError,sqlite3.Error):
            return h.out(503,{'error':'Exclusão ainda não confirmada na VPS; tente novamente'})

RECEIVED=re.compile(r'/api/vps-inbox/([a-f0-9]{32})/received')

def handle_delivery_receipt(h,engine,path):
    """Retain exact proof of the paired Redmi's completed durable copy."""
    from contextlib import closing
    import sqlite3,time
    since=cutoff(engine.DATA)
    if since is None:return h.out(404,{'error':'Saída VPS indisponível'})
    if not hmac.compare_digest(h.headers.get('Authorization','').encode(),('Bearer '+engine.KEY).encode()) or h.headers.get('X-CortaLive-Media-Consent')!='yes':
        return h.out(403,{'error':'Pareamento da VPS necessário'})
    m=RECEIVED.fullmatch(path)
    if not m:return h.out(404,{'error':'Rota inválida'})
    cid=m[1]
    try:
        if h.headers.get('Content-Type','').split(';')[0].strip().lower()!='application/json':raise ValueError()
        if not 0<int(h.headers.get('Content-Length','0'))<=180:raise ValueError()
        body=h.body()
        if (set(body)!={'size','sha256'} or type(body['size']) is not int or not 0<body['size']<=LIMIT
                or not isinstance(body['sha256'],str) or not re.fullmatch(r'[a-f0-9]{64}',body['sha256'])):
            raise ValueError()
    except (ValueError,TypeError,KeyError):
        return h.out(400,{'error':'Recibo inválido'})
    with engine.LOCK,closing(engine.db()) as c:
        c.execute('CREATE TABLE IF NOT EXISTS single_story_delivery(clip_id TEXT PRIMARY KEY,sha256 TEXT NOT NULL,size INTEGER NOT NULL,received REAL NOT NULL)')
        old=c.execute('SELECT sha256,size FROM single_story_delivery WHERE clip_id=?',(cid,)).fetchone()
        if old:
            if tuple(old)!=(body['sha256'],body['size']):return h.out(409,{'error':'Recibo não corresponde'})
        else:
            row=lookup(engine,since,cid)
            if row is None:return h.out(404,{'error':'História indisponível'})
            try:item=file_manifest(engine.DATA,row)
            except (OSError,ValueError):return h.out(409,{'error':'Arquivo indisponível'})
            if item.get('single_story') is not True or (item['sha256'],item['size'])!=(body['sha256'],body['size']):
                return h.out(409,{'error':'Recibo não corresponde'})
            with c:
                c.execute('INSERT INTO single_story_delivery VALUES (?,?,?,?)',(cid,body['sha256'],body['size'],time.time()))
    return h.out(200,{'ok':True,'clip_id':cid,'sha256':body['sha256'],'size':body['size']})
