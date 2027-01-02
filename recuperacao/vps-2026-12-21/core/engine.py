"""CortaLive Next: local-first live monitor, automatic contextual cuts, authenticated API.
Requires Python 3.10+, ffmpeg, ffprobe, yt-dlp; streamlink is recommended.
Only capture streams you have authorization to record/reuse.
"""
from __future__ import annotations
import argparse, concurrent.futures, errno, hashlib, hmac, http.cookies, http.server, importlib.util, json, math, os, re, secrets, shutil, sqlite3, statistics, subprocess, sys, tempfile, threading, time, uuid
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import parse_qs,urlsplit
from .heavy_work import WorkUnavailable, heavy_work_slot
from .resource_mode import ResourceMode
from .clip_source import resolve_clip_source
from .clip_variants import MAX_SPEECH_CHARS
from .context_v27 import MAX_STORY_SECONDS

ROOT=Path(__file__).resolve().parent.parent
try:RUNTIME_REVISION=(ROOT/'core'/'runtime_revision.txt').read_text(encoding='utf-8').strip()[:64]
except OSError:RUNTIME_REVISION='unknown'
ASSETS=ROOT/'assets' # v221-upper-logo
DATA=Path(os.environ.get('CORTALIVE_DATA',str(ROOT/'data')))
DATA.mkdir(parents=True, exist_ok=True)
DB=DATA/'next.sqlite3'

def worker_only():
    return (DATA/'worker-only.enabled').is_file()

RESOURCE_MODE=ResourceMode(DATA/'resource-mode.json')
KEYFILE=DATA/'token.txt'
if not KEYFILE.exists():
    KEYFILE.write_text(secrets.token_urlsafe(32),encoding='utf-8')
    try: os.chmod(KEYFILE,0o600)
    except OSError: pass
KEY=KEYFILE.read_text(encoding='utf-8').strip()
HOSTS={'youtube.com':'youtube','youtu.be':'youtube','twitch.tv':'twitch','kick.com':'kick','tiktok.com':'tiktok'}
STATE_ACTIVE=('QUEUED','CONNECTING','CAPTURING','RECONNECTING','ANALYZING','RENDERING','PAUSING')
STATES=STATE_ACTIVE+('PAUSED','STOPPED','FAILED','DONE')
LOCK=threading.RLock()
_MONITOR_BUSY=set()  # Claimed by this engine until the worker has settled its exit.
HEAVY_WORK_LOCK=threading.RLock()
RENDER_LOCK=HEAVY_WORK_LOCK
TRANSCRIBE_LOCK=HEAVY_WORK_LOCK
MODEL_CACHE={}
TRANSCRIPTION_LAST_ERROR=None
MAX_STREAMS=3
HYBRID_UPLOAD_SLOTS=threading.BoundedSemaphore(1)
MIN_AUTO_SCORE=86 # User requested strictly above 85
RENDER_LOCK_TIMEOUT_SECONDS=30.0



def db():
    conn=sqlite3.connect(DB,timeout=20)
    try:
        return _initialize_db(conn)
    except BaseException:
        # PRAGMA or schema initialization can fail (disk full/locked/corrupt).
        # Callers cannot close a connection that was never returned.
        conn.close()
        raise


def _initialize_db(conn):
    conn.row_factory=sqlite3.Row
    conn.execute('PRAGMA journal_mode=WAL')
    conn.executescript('''CREATE TABLE IF NOT EXISTS jobs (
     id TEXT PRIMARY KEY,url TEXT NOT NULL,platform TEXT NOT NULL,state TEXT NOT NULL,
     message TEXT NOT NULL,created REAL NOT NULL,updated REAL NOT NULL,
     segments INTEGER NOT NULL DEFAULT 0, seconds REAL NOT NULL DEFAULT 0,
     stop INTEGER NOT NULL DEFAULT 0,pause_requested INTEGER NOT NULL DEFAULT 0);
     CREATE TABLE IF NOT EXISTS clips (
     id TEXT PRIMARY KEY,job_id TEXT NOT NULL,filename TEXT NOT NULL,
     title TEXT NOT NULL,score REAL NOT NULL,duration REAL NOT NULL,
     created REAL NOT NULL, transcript TEXT NOT NULL DEFAULT '',
     FOREIGN KEY(job_id) REFERENCES jobs(id));
     CREATE TABLE IF NOT EXISTS marks (
     id TEXT PRIMARY KEY, job_id TEXT NOT NULL, offset REAL NOT NULL,
     created REAL NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
     clip_id TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '');
     CREATE INDEX IF NOT EXISTS marks_job_idx ON marks(job_id,created);
     CREATE TABLE IF NOT EXISTS layouts (job_id TEXT PRIMARY KEY,camera TEXT NOT NULL DEFAULT 'auto');''')
    job_columns={row[1] for row in conn.execute('PRAGMA table_info(jobs)')}
    if 'pause_requested' not in job_columns:
        conn.execute('ALTER TABLE jobs ADD COLUMN pause_requested INTEGER NOT NULL DEFAULT 0')
    if 'min_score' not in job_columns:conn.execute('ALTER TABLE jobs ADD COLUMN min_score INTEGER')
    from .channel_monitor import ensure_schema
    ensure_schema(conn)
    from .manual_story_worker import ensure_schema as ensure_manual_story
    ensure_manual_story(conn)
    columns = {row[1] for row in conn.execute('PRAGMA table_info(clips)')}
    if 'capture_accepted' not in columns:conn.execute('ALTER TABLE clips ADD COLUMN capture_accepted INTEGER NOT NULL DEFAULT 0')
    if 'sequence_start' not in columns:
        conn.execute('ALTER TABLE clips ADD COLUMN sequence_start REAL')
    if 'sequence_connection' not in columns:
        conn.execute('ALTER TABLE clips ADD COLUMN sequence_connection TEXT')
    conn.executescript('''CREATE TABLE IF NOT EXISTS phone_events (
      seq INTEGER PRIMARY KEY AUTOINCREMENT,event_key TEXT NOT NULL UNIQUE,
      kind TEXT NOT NULL,job_id TEXT NOT NULL,name TEXT NOT NULL,platform TEXT NOT NULL,
      created REAL NOT NULL);
      CREATE TRIGGER IF NOT EXISTS phone_capture_started AFTER UPDATE OF segments ON jobs
      WHEN OLD.segments=0 AND NEW.segments>0 AND length(NEW.id)=32
      BEGIN
        INSERT OR IGNORE INTO phone_events(event_key,kind,job_id,name,platform,created)
        VALUES('live:'||NEW.id,'live_started',NEW.id,
        COALESCE((SELECT channel_name FROM channel_streams WHERE job_id=NEW.id ORDER BY detected_at DESC LIMIT 1),NEW.url),
        NEW.platform,(julianday('now')-2440587.5)*86400.0);
      END;
      CREATE TRIGGER IF NOT EXISTS phone_clip_ready AFTER INSERT ON clips
      WHEN length(NEW.id)=32 AND COALESCE(NEW.source_platform,'')<>'hybrid'
      BEGIN
        INSERT OR IGNORE INTO phone_events(event_key,kind,job_id,name,platform,created)
        VALUES('clip:'||NEW.id,'clip_ready',NEW.job_id,COALESCE(NULLIF(NEW.source_name,''),(SELECT url FROM jobs WHERE id=NEW.job_id),''),
        COALESCE(NULLIF(NEW.source_platform,''),(SELECT platform FROM jobs WHERE id=NEW.job_id),''),
        (julianday('now')-2440587.5)*86400.0);
      END;''')
    conn.executescript('''CREATE TABLE IF NOT EXISTS clip_feedback (
      clip_id TEXT PRIMARY KEY,source_name TEXT NOT NULL,source_platform TEXT NOT NULL,
      score REAL NOT NULL,moment INTEGER NOT NULL,layout TEXT NOT NULL,updated REAL NOT NULL);
      CREATE TABLE IF NOT EXISTS clip_originals (
      clip_id TEXT PRIMARY KEY,manifest TEXT NOT NULL);
      CREATE TABLE IF NOT EXISTS clip_edits (
      id TEXT PRIMARY KEY,parent_id TEXT NOT NULL,job_id TEXT NOT NULL,mode TEXT NOT NULL,
      state TEXT NOT NULL,created REAL NOT NULL,updated REAL NOT NULL,error TEXT NOT NULL DEFAULT '',
      attempts INTEGER NOT NULL DEFAULT 0);
      CREATE INDEX IF NOT EXISTS clip_edits_parent ON clip_edits(parent_id,created);''')
    return conn


def phone_events(after=0,since=0):
    if not 0<=after<=2**63-1 or not 0<=since<=time.time()+86400:raise ValueError('Cursor inválido')
    rows=qry('SELECT seq,kind,job_id,name,platform,created FROM phone_events WHERE seq>? AND created>=? ORDER BY seq LIMIT 100',(after,max(since,time.time()-7*86400)))
    for row in rows:
        if row['name'].startswith('https://'):
            row['name']=resolve_clip_source(None,row['name'],row['platform'])['source_name']
        row['name']=row['name'][:70] or 'Canal'
    return {'events':rows,'next_cursor':rows[-1]['seq'] if rows else after}


def system_diagnostics():
    """Read-only summary: no credentials, paths, media uploads or mutations."""
    import fcntl
    from publisher_local.ui_api import HOME
    from .render_queue_v28 import snapshot
    total,used,free=shutil.disk_usage(DATA)
    result={'checked_at':time.time(),'revision':RUNTIME_REVISION,
            'storage':{'total':total,'free':free},
            'render':{'active':bool(snapshot()['current']['kind']),'queued':snapshot()['queued']},
            'publisher':{'available':False},'hybrid':{'available':False}}
    def worker_status(lock_name,stop_name):
        if (HOME/stop_name).exists():return 'paused'
        path=HOME/lock_name
        if not path.is_file():return 'offline'
        try:
            with path.open('rb') as f:
                try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
                except BlockingIOError:return 'active'
            return 'offline'
        except OSError:return 'unknown'
    dbpath=HOME/'queue.sqlite3'
    if not dbpath.is_file():return result
    try:
        c=sqlite3.connect(dbpath.resolve().as_uri()+'?mode=ro',uri=True,timeout=2)
        c.row_factory=sqlite3.Row
        try:
            tables={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if 'clips' in tables:
                from publisher_local.queue_local import clip_path
                ready=missing=0
                for row in c.execute("SELECT id,filename FROM clips WHERE state IN ('REVIEW','READY')"):
                    try:clip_path(DATA,row['filename']);ready+=1
                    except (ValueError,OSError):missing+=1
                result['publisher']={'available':True,'sender':worker_status('worker.lock','stop.request'),
                   'context':worker_status('context-worker.lock','context.stop'),'paused':(HOME/'pause').exists(),
                   'review_available':ready,'review_missing':missing,
                   'queued':c.execute("SELECT count(*) FROM zernio_submissions WHERE state='QUEUED'").fetchone()[0] if 'zernio_submissions' in tables else 0}
            if 'hybrid_events' in tables:
                rows=c.execute("SELECT action,state,last_error,count(*) AS n FROM hybrid_events GROUP BY action,state,last_error").fetchall()
                historical=sum(r['n'] for r in rows if r['action']=='ANALYZE' and r['state']=='FAILED' and r['last_error']=='FINAL_CLIP_UNAVAILABLE')
                failed=sum(r['n'] for r in rows if r['state']=='FAILED')
                result['hybrid']={'available':True,'pending_analysis':sum(r['n'] for r in rows if r['action']=='ANALYZE' and r['state'] in ('PENDING','RETRY','IN_FLIGHT','SENT')),
                   'pending_delete':sum(r['n'] for r in rows if r['action']=='DELETE' and r['state'] not in ('DONE','CANCELLED')),
                   'failed':failed-historical,'historical_unavailable':historical}
        finally:c.close()
    except (OSError,sqlite3.Error):result['queue_unavailable']=True
    return result


def save_clip_feedback(cid,moment,layout):
    from .dynamic_layout import MODES
    if type(moment) is not int or moment not in (-1,0,1) or layout not in ('',*MODES):
        raise ValueError('Avaliação inválida')
    c=qry("SELECT * FROM clips WHERE id=? AND coalesce(source_platform,'')<>'hybrid'",(cid,),True)
    if not c:raise ValueError('Clipe não encontrado')
    exe("""INSERT INTO clip_feedback VALUES(?,?,?,?,?,?,?) ON CONFLICT(clip_id) DO UPDATE SET
        moment=excluded.moment,layout=excluded.layout,updated=excluded.updated""",
        (cid,c['source_name'],c['source_platform'],c['score'],moment,layout,time.time()))
    return {'ok':True,'moment':moment,'layout':layout}


def learned_layout(name,platform):
    # Only a repeated preference for the ordinary split over impact may
    # suppress optional zooms. Never override scene safety or a manual choice.
    rows=qry("SELECT layout FROM clip_feedback WHERE source_name=? AND source_platform=? AND layout<>'' ORDER BY updated DESC LIMIT 20",(name,platform))
    if len(rows)>=3 and sum(r['layout']=='reaction' for r in rows)/len(rows)>=.75:return 'reaction'
    return ''


def rated_candidate_priority(job_id,score):
    source=qry('SELECT * FROM channel_streams WHERE job_id=? ORDER BY detected_at DESC LIMIT 1',(job_id,),True)
    parent=qry('SELECT url,platform FROM jobs WHERE id=?',(job_id,),True)
    identity=resolve_clip_source(source,(parent or {}).get('url',''),(parent or {}).get('platform',''))
    rows=qry("SELECT moment FROM clip_feedback WHERE source_name=? AND source_platform=? AND moment<>0 AND abs(score-?)<=5 ORDER BY updated DESC LIMIT 20",(identity['source_name'],identity['source_platform'],score))
    manual=sum(r['moment'] for r in rows)/len(rows) if len(rows)>=3 else 0.
    from publisher_local.performance import priority
    home=Path(os.environ.get('CORTALIVE_PUBLISHER_HOME',str(Path.home()/'.cortalive-publisher-local')))
    return max(-1.,min(1.,manual+priority(home/'queue.sqlite3',identity['source_name'],identity['source_platform'],score)))


def streamer_stats():
    rows=qry("""SELECT source_name,source_platform,count(*) AS clips,avg(score) AS avg_score,
      sum(duration) AS seconds FROM clips WHERE coalesce(source_platform,'')<>'hybrid'
      GROUP BY source_name,source_platform""")
    result={(r['source_name'],r['source_platform']):r for r in rows}
    for r in qry("""SELECT source_name,source_platform,count(*) AS rated,
      sum(moment=1) AS liked,sum(moment=-1) AS disliked FROM clip_feedback GROUP BY source_name,source_platform"""):
        key=(r['source_name'],r['source_platform'])
        result.setdefault(key,{'source_name':key[0],'source_platform':key[1],'clips':0,'avg_score':None,'seconds':0}).update(r)
    return sorted(result.values(),key=lambda x:(-x['clips'],x['source_name'] or ''))


def original_window(cid):
    row=qry('SELECT manifest FROM clip_originals WHERE clip_id=?',(cid,),True)
    if not row:return None
    try:
        m=json.loads(row['manifest']);folder=(DATA/'sessions'/m['job_id']).resolve()
        if not re.fullmatch(r'[a-f0-9]{32}',m['job_id']):return None
        files=[]
        for item in m['files']:
            path=Path(item['path'])
            if path.is_symlink() or not path.resolve(strict=True).is_relative_to(folder):return None
            st=path.stat()
            if not path.is_file() or (st.st_size,st.st_mtime_ns)!=(item['size'],item['mtime_ns']):return None
            files.append(path)
        if not files or not 0<=m['offset'] or not 2<=m['duration']<=600:return None
        return m,files
    except (OSError,KeyError,TypeError,ValueError):return None


def edition_window(cid,mode):
    from .clip_reedit import EXTENSIONS, with_extension
    window=original_window(cid)
    if mode not in EXTENSIONS or not window:return window
    return with_extension(window,DATA/'sessions'/window[0]['job_id'],mode)


def clip_tools(cid):
    c=qry("SELECT id FROM clips WHERE id=? AND coalesce(source_platform,'')<>'hybrid'",(cid,),True)
    if not c:raise ValueError('Clipe não encontrado')
    feedback=qry('SELECT moment,layout FROM clip_feedback WHERE clip_id=?',(cid,),True) or {'moment':0,'layout':''}
    from .clip_reedit import actions
    from .clip_variants import SQL_MODES,REQUESTED
    from . import render_queue_v28 as queue
    window=original_window(cid)
    edits=qry(f"SELECT id,mode,state,error FROM clip_edits WHERE parent_id=? AND (mode NOT IN {SQL_MODES} OR state='done') ORDER BY created DESC LIMIT 12",(cid,))
    active=queue.active_edit_progress()
    automatic_modes=set(REQUESTED)|set(REQUESTED.values())
    for edit in edits:
        if edit['state']=='rendering' and active.get('id')==edit['id']:
            edit.update(remaining_percent=100-min(99,active['progress']),phase=active['note'])
        elif edit['state']=='pending':
            edit.update(remaining_percent=100,phase='Na fila')
        elif edit['state']=='done':
            edit.update(remaining_percent=0)
        else:
            edit.update(remaining_percent=None)
        if edit['mode'] not in automatic_modes or edit['state']!='done':continue
        alt=DATA/'edits'/(edit['id']+'.mp4')
        if alt.is_symlink() or not alt.is_file():
            edit.update(state='error',remaining_percent=None,error='Arquivo desta versão não encontrado')
    return {'feedback':feedback,'original_available':window is not None,
            'edit_extensions':actions(window,DATA/'sessions'/window[0]['job_id']) if window else [],
            'edits':edits,'variation_modes':list(REQUESTED)}


def request_clip_edit(cid,mode):
    from .dynamic_layout import MODES
    from . import render_queue_v28 as queue
    from .clip_reedit import EXTENSIONS
    from .clip_variants import SQL_MODES,REQUESTED
    if not isinstance(mode,str) or (mode not in MODES and mode not in EXTENSIONS and mode not in REQUESTED):raise ValueError('Escolha uma variação, ajuste de final ou enquadramento válido')
    with LOCK:
        c=qry("SELECT * FROM clips WHERE id=? AND coalesce(source_platform,'')<>'hybrid'",(cid,),True)
        if not c:raise ValueError('Clipe original não encontrado')
        window=edition_window(cid,mode)
        if not window:raise ValueError('Gravação original não disponível para reeditar')
        existing=qry("SELECT id FROM clip_edits WHERE parent_id=? AND mode=? AND state IN ('pending','rendering','done')",(cid,mode),True)
        if existing:return existing['id']
        if qry(f"SELECT id FROM clip_edits WHERE parent_id=? AND state IN ('pending','rendering') AND mode NOT IN {SQL_MODES}",(cid,),True):raise ValueError('Já existe uma edição em andamento')
        if len(qry(f"SELECT id FROM clip_edits WHERE state IN ('pending','rendering') AND mode NOT IN {SQL_MODES}"))>=3:raise ValueError('Fila de novas edições cheia')
        if len(qry(f"SELECT id FROM clip_edits WHERE parent_id=? AND state='done' AND mode NOT IN {SQL_MODES}",(cid,)))>=5:raise ValueError('Limite de cinco versões alternativas por clipe')
        ident=uuid.uuid4().hex;now=time.time()
        exe('INSERT INTO clip_edits(id,parent_id,job_id,mode,state,created,updated) VALUES(?,?,?,?,?,?,?)',(ident,cid,c['job_id'],mode,'pending',now,now))
        queue.enqueue_edit(sys.modules[__name__],ident)
        return ident


def cleanup_clip_edits():
    # Only remove managed alternatives when the parent was deleted.
    for row in qry("SELECT e.id FROM clip_edits e LEFT JOIN clips c ON c.id=e.parent_id WHERE c.id IS NULL AND e.state<>'rendering'"):
        ident=row['id']
        if re.fullmatch(r'[a-f0-9]{32}',ident):
            p=DATA/'edits'/(ident+'.mp4')
            if not p.is_symlink():
                try:p.unlink(missing_ok=True)
                except OSError:continue
        exe('DELETE FROM clip_edits WHERE id=?',(ident,))
    exe('DELETE FROM clip_originals WHERE clip_id NOT IN (SELECT id FROM clips)')


def qry(sql,params=(),one=False):
    with LOCK:
        c=db()
        try:
            rows=c.execute(sql,params).fetchone() if one else c.execute(sql,params).fetchall()
            return dict(rows) if one and rows is not None else ([dict(x) for x in rows] if not one else None)
        finally: c.close()


def exe(sql,params=()):
    with LOCK:
        c=db()
        try:
            result=c.execute(sql,params);c.commit();return result.rowcount
        finally:c.close()


def logjob(jid,state=None,message=None,segments=None,seconds=None):
    vals=[];par=[]
    for k,v in [('state',state),('message',message),('segments',segments),('seconds',seconds)]:
        if v is not None:
            if k=='state':
                vals.append('state=CASE WHEN pause_requested=1 AND ?<>"PAUSED" THEN state ELSE ? END');par.extend((v,v))
            else: vals.append(k+'=?');par.append(v)
    vals.append('updated=?');par.append(time.time());par.append(jid)
    exe('UPDATE jobs SET '+','.join(vals)+' WHERE id=?',par)


def normalize_url(url):
    if not isinstance(url,str) or len(url)>2000: raise ValueError('Endereço inválido')
    try:
        u=urlsplit(url.strip())
        if u.scheme!='https' or u.username or u.password or u.port not in (None,443): raise ValueError()
        host=(u.hostname or '').lower()
        p=next((v for h,v in HOSTS.items() if host==h or host.endswith('.'+h)),None)
        if not p or not (u.path.strip('/') or u.query): raise ValueError()
        return p
    except ValueError: raise ValueError('Cole um link HTTPS válido do YouTube, Twitch, Kick ou TikTok')


def validate_min_score(value):
    if type(value) is not int or not 0<=value<=100:raise ValueError('Escolha uma nota inteira entre 0 e 100')
    return value


def job_min_score(jid):
    row=qry('SELECT j.min_score AS job_score,c.min_score AS channel_score FROM jobs j LEFT JOIN channel_streams cs ON cs.job_id=j.id LEFT JOIN channels c ON c.id=cs.channel_id WHERE j.id=? ORDER BY cs.detected_at DESC LIMIT 1',(jid,),True)
    if row:
        for value in (row['job_score'],row['channel_score']):
            if type(value) is int and 0<=value<=100:return value
    return MIN_AUTO_SCORE


def set_min_score(kind,ident,value):
    value=validate_min_score(value)
    table={'jobs':'jobs','channels':'channels'}.get(kind)
    if not table:raise ValueError('Configuração inválida')
    if not exe('UPDATE '+table+' SET min_score=?,updated=? WHERE id=?',(value,time.time(),ident)):raise ValueError('Monitoramento não encontrado')
    return {'ok':True,'min_score':value}


def create(url,min_score=None):
    if min_score is not None:validate_min_score(min_score)
    platform=normalize_url(url);j=uuid.uuid4().hex;now=time.time()
    with LOCK:
        if len(qry('SELECT id FROM jobs WHERE state IN ("QUEUED","CONNECTING","CAPTURING","RECONNECTING","ANALYZING","RENDERING","PAUSING")'))>=MAX_STREAMS:
            raise ValueError('Limite de 3 lives simultâneas. Pare uma transmissão para iniciar outra.')
        exe('INSERT INTO jobs (id,url,platform,state,message,created,updated,segments,seconds,stop) VALUES (?,?,?,?,?,?,?,?,?,?)',(j,url.strip(),platform,'QUEUED','Aguardando motor disponível',now,now,0,0,0))
        exe('INSERT INTO layouts (job_id,camera) VALUES (?,?)',(j,'auto'))
        if min_score is not None:exe('UPDATE jobs SET min_score=? WHERE id=?',(min_score,j))
    return qry('SELECT * FROM jobs WHERE id=?',(j,),True)


def create_auto(stream):
    now=time.time();url=stream['channel_url'];platform=stream['platform'];existing=stream.get('existing_job_id')
    with LOCK:
        if existing and qry('SELECT id FROM jobs WHERE id=?',(existing,),True):
            exe('UPDATE jobs SET state="QUEUED",message="Canal retomado; aguardando vaga",stop=0,updated=? WHERE id=?',(now,existing))
            j=existing
        else:
            j=uuid.uuid4().hex
            exe('INSERT INTO jobs (id,url,platform,state,message,created,updated,segments,seconds,stop) VALUES (?,?,?,?,?,?,?,?,?,?)',(j,url,platform,'QUEUED','Transmissão detectada automaticamente; aguardando vaga',now,now,0,0,0))
            exe('INSERT INTO layouts (job_id,camera) VALUES (?,?)',(j,'auto'))
    return j

CHANNEL_MONITOR=None
CHANNEL_MONITOR_LOCK=threading.RLock()
def channel_monitor():
    global CHANNEL_MONITOR
    with CHANNEL_MONITOR_LOCK:
        if CHANNEL_MONITOR is None:
            from .channel_monitor import ChannelMonitor,ensure_schema,YtDlpProvider
            conn=sqlite3.connect(DB,timeout=20,check_same_thread=False);conn.row_factory=sqlite3.Row
            ensure_schema(conn)
            def stop_job(jid): exe('UPDATE jobs SET stop=1,updated=? WHERE id=?',(time.time(),jid))
            CHANNEL_MONITOR=ChannelMonitor(conn,YtDlpProvider(),create_auto,stop_job)
        return CHANNEL_MONITOR

def channel_monitor_loop():
    mon=channel_monitor()
    mon.conn.execute('UPDATE channels SET next_poll=0 WHERE enabled=1');mon.conn.commit()
    while True:
        now=time.time()
        try:
            due=mon.conn.execute('SELECT id FROM channels WHERE enabled=1 AND next_poll<=? ORDER BY next_poll LIMIT 100',(now,)).fetchall()
            def check_one(row):
                try: mon.check(row['id'])
                except Exception as err:
                    from .channel_monitor import sanitized_diagnostic
                    print('CHANNEL_POLL_ERROR',row['id'],sanitized_diagnostic(err),flush=True)
            with concurrent.futures.ThreadPoolExecutor(max_workers=3,thread_name_prefix='channel-poll') as pool:
                list(pool.map(check_one,due))
        except Exception as err:
            from .channel_monitor import sanitized_diagnostic
            print('CHANNEL_MONITOR_ERROR',sanitized_diagnostic(err),flush=True)
        time.sleep(5)


def set_camera(jid,value):
    from .dynamic_layout import PREFERENCES
    if value not in PREFERENCES:
        raise ValueError('Escolha um enquadramento válido')
    if not qry('SELECT id FROM jobs WHERE id=?',(jid,),True):raise ValueError('Monitoramento não encontrado')
    exe('INSERT INTO layouts(job_id,camera) VALUES(?,?) ON CONFLICT(job_id) DO UPDATE SET camera=excluded.camera',(jid,value))
    return {'ok':True,'camera':value,'message':'Configuração aplicada aos próximos cortes'}


def pause_manual_job(jid):
    with LOCK:
        job=qry('SELECT * FROM jobs WHERE id=?',(jid,),True)
        if not job:raise ValueError('Monitoramento não encontrado')
        if qry('SELECT channel_id FROM channel_streams WHERE job_id=?',(jid,),True):
            raise ValueError('A pausa deste controle está disponível para monitoramentos manuais')
        if job['state']=='PAUSED' and job.get('pause_requested'):
            return {'id':jid,'state':'PAUSED','ok':True}
        if job.get('pause_requested'):
            return {'id':jid,'state':'PAUSING','ok':True}
        if job.get('stop') or job['state'] not in STATE_ACTIVE:
            raise ValueError('Este monitoramento não pode ser pausado agora')
        state='PAUSED' if job['state']=='QUEUED' and jid not in _MONITOR_BUSY else 'PAUSING'
        message=('Monitoramento pausado; segmentos e ID preservados' if state=='PAUSED'
                 else 'Pausa solicitada; salvando o último bloco com segurança')
        written=exe('UPDATE jobs SET pause_requested=1,state=?,message=?,updated=? WHERE id=? AND state=? AND pause_requested=0 AND stop=0',
                    (state,message,time.time(),jid,job['state']))
        if not written:raise ValueError('Monitoramento mudou de estado; confira e tente novamente')
        return {'id':jid,'state':state,'ok':True}


def resume_manual_job(jid):
    job=qry('SELECT * FROM jobs WHERE id=?',(jid,),True)
    if not job:raise ValueError('Monitoramento não encontrado')
    if qry('SELECT channel_id FROM channel_streams WHERE job_id=?',(jid,),True):
        raise ValueError('A retomada deste controle está disponível para monitoramentos manuais')
    if job['state']!='PAUSED' or not job.get('pause_requested'):
        raise ValueError('Aguarde o salvamento do bloco antes de retomar')
    exe('UPDATE jobs SET state="QUEUED",pause_requested=0,stop=0,message=?,updated=? WHERE id=? AND state="PAUSED" AND pause_requested=1',
        ('Retomando o mesmo monitoramento',time.time(),jid))
    return {'id':jid,'state':'QUEUED','ok':True}


def monitoring_url_key(url):
    from .channel_monitor import parse_channel_url
    try:
        parsed=parse_channel_url(url)
        return parsed['platform'],parsed['url']
    except ValueError:
        # Individual broadcasts remain distinct; do not collapse video IDs.
        parsed=urlsplit(url.strip())
        return normalize_url(url),(parsed.hostname or '').lower(),parsed.path.rstrip('/'),parsed.query


def restart_stopped_job(jid):
    """User-requested fresh search; leave completed history and media untouched."""
    with LOCK:
        old=qry('SELECT * FROM jobs WHERE id=?',(jid,),True)
        if not old or old['state']!='STOPPED' or not old['stop']:
            raise ValueError('Este monitoramento não está parado por você')
        if qry('SELECT channel_id FROM channel_streams WHERE job_id=?',(jid,),True):
            raise ValueError('Retome os canais automáticos pela aba Seguindo')
        key=monitoring_url_key(old['url'])
        for job in qry('SELECT * FROM jobs WHERE state IN ("QUEUED","CONNECTING","CAPTURING","RECONNECTING","ANALYZING","RENDERING","PAUSING","PAUSED")'):
            try:matches=monitoring_url_key(job['url'])==key
            except ValueError:continue
            if matches:
                if job['state']=='PAUSED':raise ValueError('Já existe um monitoramento pausado para esta live. Retome-o na lista de ativos.')
                return {'ok':True,'id':job['id'],'state':job['state'],'already_active':True}
        # A followed channel owns its capture lifecycle; avoid competing workers.
        for channel in qry('SELECT url FROM channels WHERE enabled=1'):
            try:matches=monitoring_url_key(channel['url'])==key
            except ValueError:continue
            if matches:raise ValueError('Este canal já é acompanhado automaticamente. Confira a aba Seguindo.')
        layout=qry('SELECT camera FROM layouts WHERE job_id=?',(jid,),True)
        new=create(old['url'],job_min_score(jid))
        from .dynamic_layout import PREFERENCES
        if layout and layout['camera'] in PREFERENCES:
            set_camera(new['id'],layout['camera'])
        return {'ok':True,'id':new['id'],'state':new['state'],'already_active':False}


def mark_moment(jid,note=''):
    with LOCK:
        job=qry('SELECT * FROM jobs WHERE id=?',(jid,),True)
        if not job:raise ValueError('Monitoramento não encontrado')
        if job['stop'] or job['state'] not in ('CAPTURING','ANALYZING','RENDERING') or job['seconds']<3:
            raise ValueError('Espere o primeiro bloco de vídeo antes de marcar')
        # mark a moment within the current not-yet-closed ~20s segment
        anchor=max(0,float(job['seconds'])+min(16,max(0,time.time()-job['updated'])))
        markid=uuid.uuid4().hex
        exe('INSERT INTO marks(id,job_id,offset,created,status,clip_id,note) VALUES (?,?,?,?,?,?,?)',
            (markid,jid,round(anchor,2),time.time(),'pending','',str(note or '')[:120]))
    return qry('SELECT * FROM marks WHERE id=?',(markid,),True)


def delete_job(jid):
    with LOCK:
        job=qry('SELECT * FROM jobs WHERE id=?',(jid,),True)
        if not job:raise ValueError('Monitoramento não encontrado')
        if job['state'] in STATE_ACTIVE:raise ValueError('Pare a live e aguarde finalizar antes de excluir')
        exe('DELETE FROM marks WHERE job_id=?',(jid,))
        exe('DELETE FROM layouts WHERE job_id=?',(jid,))
        exe('DELETE FROM jobs WHERE id=?',(jid,))
    # Preserve separately saved clips from this job; delete only capture history.
    shutil.rmtree(DATA/'sessions'/jid,ignore_errors=True)
    return {'ok':True,'clips_preserved':True}


def check_media(path):
    r=subprocess.run(['ffprobe','-v','error','-show_entries','format=duration','-of','default=noprint_wrappers=1:nokey=1',str(path)],capture_output=True,text=True,timeout=18)
    if r.returncode: return 0
    try: return max(0.,float(r.stdout.strip()))
    except ValueError: return 0


def score_audio(path):
    """Extract objective sound activity, loudness and pauses. No fake 'AI certainty'."""
    try:
        proc=subprocess.run(['ffmpeg','-hide_banner','-nostdin','-i',str(path),'-vn',
                             '-af','volumedetect,silencedetect=noise=-38dB:d=0.3',
                             '-f','null','-'],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,text=True,timeout=40)
        s=proc.stderr
        mean=re.search(r'mean_volume:\s*(-?[\d.]+) dB',s)
        peak=re.search(r'max_volume:\s*(-?[\d.]+) dB',s)
        silence=sum(float(x) for x in re.findall(r'silence_duration:\s*([\d.]+)',s))
        return (float(mean.group(1)) if mean else -45.,float(peak.group(1)) if peak else -30.,silence)
    except (OSError,subprocess.TimeoutExpired): return (-45.,-30.,0.)


def score_segment(path,history):
    dur=check_media(path)
    if dur<2: return (0,dur)
    mean,peak,silence=score_audio(path)
    baseline=statistics.median([a[0] for a in history[-12:]]) if history else -29.
    surprise=max(0,min(25,(mean-baseline)*3.5))
    # Level, novelty, continuous action: higher score is a candidate, not proof of humor.
    intensity=max(0,min(25,(mean+45)*1.4))
    transient=max(0,min(20,(peak-mean-4)*1.2))
    speech=max(0,min(20,20*(1-min(1,silence/max(dur,1)))))
    value=max(0,min(100,10+intensity+transient+surprise+speech))
    history.append((mean,peak,silence,dur))
    return value,dur


def camera_for_render(files, intermediate, start=0, duration=10, side=None):
    """Find the overlay in the footage included in this cut."""
    from .layout_v3 import video_size
    from .webcam_rect_v27 import detect

    width,height=video_size(intermediate)
    if height>width*1.32:
        return None
    box=detect(intermediate,start=start,duration=duration,side=side)
    if box and len(box)>=7:
        aspect=(box[5]*width)/(box[6]*height) if box[6] else 0
        if not 1.28<=aspect<=2.6 or box[5]*box[6]>.18:
            return None
    return box


def automatic_camera_for_render(files,intermediate,start=0,duration=10):
    """Keep reaction insets, but recognize a prominent full-frame speaker."""
    box=camera_for_render(files,intermediate,start,duration)
    from .camera_single import is_single_camera, sample_face_profile, track_video
    profile=sample_face_profile(intermediate,start,duration,samples=7)
    if box:
        from .camera_single import camera_face_confidence
        # A confirmed webcam face outranks larger incidental faces in gameplay.
        # This is decided from the current footage, never from channel history.
        # Require a strict majority of the seven clip-wide samples. Three
        # detections can still mean the streamer is absent for most of a long
        # cut, leaving an empty chair in the reaction panel.
        if camera_face_confidence(intermediate,box,start,duration,samples=7) >= 4/7:
            return box,None
        return None,track_video(intermediate,start,duration)
    if is_single_camera(profile,None):
        return None,track_video(intermediate,start,duration)
    return None,None


def manually_selected_camera(side,files,intermediate,start=0,duration=10):
    found=camera_for_render(files,intermediate,start,duration,side=side)
    if found:return found
    width=.25
    return (side,.12 if side=='left' else .88,.16,
            0. if side=='left' else 1.-width,.10,width,.30)


def ffmpeg_filter(src,box=None,with_subtitles=False,with_logo=False,
                  layout_mode='auto',focus_tracks=None,duration=30,start=0,face_track=None,brand_title=None):
    from .layout_v3 import filter_graph
    return filter_graph(src,camera=box,
                        width=int(os.environ.get('CORTALIVE_RENDER_WIDTH','720')),
                        with_logo=with_logo,with_subtitles=with_subtitles,
                        layout_mode=layout_mode,focus_tracks=focus_tracks,
                        duration=duration,start=start,face_track=face_track,brand_title=brand_title)


def _render_log(jid, phase, state, elapsed=None, reason=None):
    folder=DATA/'sessions'/jid
    try:
        folder.mkdir(parents=True,exist_ok=True)
        line=f'{time.strftime("%Y-%m-%dT%H:%M:%S%z")} phase={phase} state={state}'
        if elapsed is not None:line+=f' elapsed_s={max(0.0,elapsed):.3f}'
        if reason:line+=f' reason={str(reason).replace(chr(10), " ")[:180]}'
        with (folder/'render.log').open('a',encoding='utf-8') as out:out.write(line+'\n')
    except OSError:
        pass


@contextmanager
def _bounded_rlock(lock, phase, jid, timeout=RENDER_LOCK_TIMEOUT_SECONDS, progress=3, check=None):
    from . import render_queue_v28 as queue
    started=time.monotonic()
    queue.update_progress(progress,f'Aguardando lock: {phase}')
    _render_log(jid,phase,'waiting')
    deadline=started+max(0.0,float(timeout))
    while True:
        if check is not None:check()
        remaining=deadline-time.monotonic()
        if remaining<=0:
            elapsed=time.monotonic()-started
            _render_log(jid,phase,'timeout',elapsed,'lock ocupado')
            raise WorkUnavailable(f'Tempo limite aguardando lock de {phase}; tarefa preservada para nova tentativa.')
        if lock.acquire(timeout=min(0.1,remaining)):break
    _render_log(jid,phase,'acquired',time.monotonic()-started)
    try:
        yield
    finally:
        lock.release()


@contextmanager
def _render_resource_slot(jid,cancel_event=None):
    from . import render_queue_v28 as queue
    def check_cancel():
        if cancel_event is not None and cancel_event.is_set():
            raise WorkUnavailable('Renderização cancelada; live preservada.')
    with _bounded_rlock(RENDER_LOCK,'engine_lock',jid,check=check_cancel):
        started=time.monotonic()
        queue.update_progress(5,'Aguardando lock entre processos')
        _render_log(jid,'process_lock','waiting')
        try:
            with heavy_work_slot(DATA/'heavy-work.lock',blocking=True,
                                 lock_timeout=RENDER_LOCK_TIMEOUT_SECONDS,
                                 resource_mode=RESOURCE_MODE,check=check_cancel):
                _render_log(jid,'process_lock','acquired',time.monotonic()-started)
                yield
        except WorkUnavailable as exc:
            _render_log(jid,'process_lock','deferred',time.monotonic()-started,str(exc))
            raise


def _transcribe_local(src, check_cancel):
    """Use an already-installed multilingual whisper.cpp model without downloads."""
    home=Path.home()/'.cortalive-publisher-local'
    binary=os.environ.get('CORTALIVE_WHISPER_CLI') or (
        str(home/'bin'/'whisper-cli') if os.access(home/'bin'/'whisper-cli',os.X_OK)
        else shutil.which('whisper-cli'))
    model=Path(os.environ.get('CORTALIVE_WHISPER_CPP_MODEL',str(home/'models'/'ggml-base.bin')))
    if not binary or not model.is_file():
        return None
    with tempfile.TemporaryDirectory(prefix='cortalive-transcript-') as temp:
        out=Path(temp)/'result'
        command=[binary,'-m',str(model),'-f',str(src),'-l','pt','-t','2','-ng',
                 '-bs','1','-bo','1','-oj','-of',str(out)]
        check_cancel()
        with subprocess.Popen(command,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL) as process:
            try:
                deadline=time.monotonic()+180
                while process.poll() is None:
                    check_cancel()
                    if time.monotonic() >= deadline:
                        raise subprocess.TimeoutExpired(command,180)
                    time.sleep(.1)
                if process.returncode:
                    raise subprocess.CalledProcessError(process.returncode,command)
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:process.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
        check_cancel()
        payload=json.loads(out.with_suffix('.json').read_text(encoding='utf-8'))
    clean=[]
    for item in payload.get('transcription',[]):
        if not isinstance(item,dict):continue
        text=item.get('text')
        offsets=item.get('offsets')
        if not isinstance(text,str) or not isinstance(offsets,dict):continue
        phrase=text.strip()
        tokens=re.findall(r'\w+',phrase.lower(),re.UNICODE)
        if phrase.startswith(('[','(','♪')) or len(tokens)<2 or len(phrase)>MAX_SPEECH_CHARS:continue
        if len(tokens)>7 and len(set(tokens))/len(tokens)<.42:continue
        start,end=offsets.get('from'),offsets.get('to')
        if type(start) is not int or type(end) is not int or not 0<=start<end:continue
        clean.append((round(start/1000,2),round(end/1000,2),phrase))
    return clean


def transcribe(src, jid='unknown', cancel_event=None, *, story_words=False):
    global TRANSCRIPTION_LAST_ERROR
    TRANSCRIPTION_LAST_ERROR=None
    if os.environ.get('CORTALIVE_TRANSCRIBE','1')!='1':
        TRANSCRIPTION_LAST_ERROR='transcrição desativada'
        return []
    def check_cancel():
        if cancel_event is not None and cancel_event.is_set():
            raise WorkUnavailable('Renderização cancelada durante a transcrição; live preservada.')
    try:
        from faster_whisper import WhisperModel
        with _bounded_rlock(TRANSCRIBE_LOCK,'transcription_lock',jid,progress=23,check=check_cancel):
            name=os.environ.get('CORTALIVE_WHISPER_MODEL','base')
            if name not in MODEL_CACHE:
                MODEL_CACHE[name]=WhisperModel(name,device='cpu',compute_type='int8',cpu_threads=2)
            # Decode the PCM16 mono WAV directly to avoid PyAV 19 incompatibility.
            import wave,numpy as np
            with wave.open(str(src),'rb') as wav:
                if (wav.getnchannels(),wav.getsampwidth(),wav.getframerate())!=(1,2,16000):
                    raise ValueError('Áudio precisa ser WAV PCM16 mono 16 kHz')
                samples=np.frombuffer(wav.readframes(wav.getnframes()),dtype=np.int16).astype(np.float32)/32768.0
            segs,_=MODEL_CACHE[name].transcribe(samples,language='pt',vad_filter=not story_words,beam_size=3,
                                                  condition_on_previous_text=False,word_timestamps=story_words)
            clean=[]
            for x in segs:
                phrase=x.text.strip()
                tokens=re.findall(r'\w+',phrase.lower(),re.UNICODE)
                if len(tokens)<2 or len(phrase)>MAX_SPEECH_CHARS:continue
                if len(tokens)>7 and len(set(tokens))/len(tokens)<0.42:continue
                if x.avg_logprob<-0.95 or x.no_speech_prob>0.72:continue
                a,b=round(float(x.start),2),round(float(x.end),2)
                if story_words:
                    from .story_single import split_timed_reaction_clauses
                    timed=[(float(w.start),float(w.end),w.word) for w in x.words or () if w.probability>=.24]
                    clean.extend(split_timed_reaction_clauses(a,b,phrase,timed))
                else:
                    clean.append((a,b,phrase))
            return clean
    except WorkUnavailable:
        raise
    except Exception as e:
        try:
            with _bounded_rlock(TRANSCRIBE_LOCK,'transcription_lock',jid,progress=23,check=check_cancel):
                local=_transcribe_local(src,check_cancel)
            if local is not None:
                return local
        except WorkUnavailable:
            raise
        except Exception as fallback_error:
            e=fallback_error
        TRANSCRIPTION_LAST_ERROR=(str(e).splitlines()[-1] if str(e) else type(e).__name__)[:180]
        print('Transcrição indisponível:',TRANSCRIPTION_LAST_ERROR[:140],file=sys.stderr)
        return []


def smart_title(lines,manual=False):
    sentences=[]
    original=[x for x in lines if len(x)>3 and x[3]=='streamer'] or lines
    for item in original:
        _,_,s=item[:3]
        for part in re.split(r'(?<=[!?.])\s+',s):
            part=re.sub(r'\s+',' ',part).strip(' -,.')
            if 14<=len(part)<=100:
                quality=(min(60,len(part))*.25)+(6 if '?' in part or '!' in part else 0)
                quality+=min(12,len(set(part.lower().split())))
                sentences.append((quality,part))
    if sentences:
        title=max(sentences,key=lambda x:x[0])[1][:84].strip()
        if len(title)>72:title=title[:72].rsplit(' ',1)[0]
        return title[0].upper()+title[1:]
    return 'Momento marcado por você' if manual else 'Destaque de áudio da transmissão'


def make_ass(lines,path):
    from .speaker import make_ass as render_speaker_captions
    return render_speaker_captions(lines,path)


def make_brand_title(title,duration,path):
    text=re.sub(r'[\\{}\r\n]+',' ',str(title or '')).strip()[:46]
    if not text or text in ('Destaque de áudio da transmissão','Momento marcado por você'):
        return False
    end=max(2.0,float(duration))
    stamp=f'0:{int(end//60):02d}:{end%60:05.2f}'
    path.write_text(
        '[Script Info]\nScriptType: v4.00+\nPlayResX: 720\nPlayResY: 154\n'
        '[V4+ Styles]\nFormat: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding\n'
        'Style: Brand,Arial,25,&H00FFFFFF,&H0000FFFF,&H00101010,&H00000000,-1,0,0,0,100,100,0,0,1,2,1,5,150,150,0,1\n'
        '[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n'
        f'Dialogue: 0,0:00:00.00,{stamp},Brand,,0,0,0,,{text}\n',encoding='utf-8')
    return True
    def esc(s):return s.replace('\\','').replace('{','(').replace('}',')').replace('\n',' ')
    s='''[Script Info]\nScriptType: v4.00+\nPlayResX: 540\nPlayResY: 960\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\nStyle: Words,Arial,38,&H00FFFFFF,&H0000FFFF,&H00101010,&H00000000,-1,0,0,0,100,100,0,0,1,3,1,2,35,35,85,1\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n'''
    def t(v):
        h=int(v//3600);m=int((v%3600)//60);sec=v%60
        return f'{h}:{m:02d}:{sec:05.2f}'
    for a,b,txt in lines:
        # Short sentence chunks yield dynamic captions, not a static black bar.
        words=txt.split(); n=max(1,math.ceil(len(words)/6))
        for i in range(n):
            x=a+(b-a)*i/n;y=a+(b-a)*(i+1)/n
            caption=' '.join(words[i*6:(i+1)*6]);
            s+=f'Dialogue: 0,{t(x)},{t(y)},Words,,0,0,0,,{esc(caption)}\n'
    path.write_text(s,encoding='utf-8-sig')


def render_clip(jid,files,score,offset=0,seconds=90,manual=False,priority=None,cancel_event=None,clip_id=None,edit_parent=None,edit_mode=None,semantic_override=None,opening_enabled=True,output_window=None,variant_manifest=None,*,filter_complex_threads=2,manual_story_meta=None,story_part=None):
    if story_part is not None:
        parent=(DATA/'temp'/'long-stories').resolve()
        p=Path(story_part)
        if (edit_parent or not p.is_absolute() or p != p.resolve()
                or not p.is_relative_to(parent) or not p.parent.is_dir()
                or not re.fullmatch(r'part-[0-9]{6}\.mp4',p.name)
                or not math.isfinite(seconds) or not 5<=seconds<=240):
            raise ValueError('Parte privada inválida')
        if p.exists():raise FileExistsError(p)
        semantic_override=[]
        opening_enabled=False
    if not files:return None
    # Give the already-authorized VPS analysis a bounded head start BEFORE
    # acquiring the heavy rendering slot. Never block capture or manual priority.
    semantic=[]; editorial_analysis=None; opening_delta=0.
    from . import clip_variants
    variant=clip_variants.REQUESTED.get(edit_mode) if edit_parent else None
    def yield_variant():
        if not variant:return False
        from . import render_queue_v28 as queue
        if not queue.variant_should_yield():return False
        if output_window is not None:output_window['variant_interrupted']=True
        return True
    from . import dynamic_layout
    layout=qry('SELECT camera FROM layouts WHERE job_id=?',(jid,),True)
    if semantic_override is not None:
        semantic=dynamic_layout.validate_context(semantic_override,seconds);home=Path(os.environ.get("CORTALIVE_PUBLISHER_HOME",str(Path.home()/".cortalive-publisher-local")))
    elif not edit_parent and clip_id and dynamic_layout.normalize_preference((layout or {}).get('camera','auto'))=='auto':
        home=Path(os.environ.get('CORTALIVE_PUBLISHER_HOME',str(Path.home()/'.cortalive-publisher-local')))
        deadline=time.monotonic()+150;initial=time.monotonic()+5
        from . import render_queue_v28 as queue
        while True:
            if cancel_event is not None and cancel_event.is_set():return None
            if priority=='auto' and queue.manual_pending():return None
            state,semantic=dynamic_layout.read_source_context(home,clip_id,files,offset,seconds)
            if priority=='auto':
                full_state,full_result=dynamic_layout.read_source_context(home,clip_id,files,offset,seconds,full=True)
                if full_state=='READY':editorial_analysis=full_result
                if state=='READY' and full_state=='WAITING' and time.monotonic()<deadline:
                    queue.update_progress(3,'Aguardando desfecho contextual')
                    time.sleep(1);continue
            if state=='READY' or state=='UNAVAILABLE' or (state=='MISSING' and time.monotonic()>initial) or time.monotonic()>=deadline:break
            queue.update_progress(3,'Aguardando contexto visual da VPS (limite de espera)')
            time.sleep(1)
        _render_log(jid,'semantic_layout','ready' if semantic else 'local_fallback',reason=state)
    if priority=='auto' and editorial_analysis:
        from .context_v27 import check_review_moment
        check_review_moment(editorial_analysis,seconds,score,job_min_score(jid))
    # Recording never waits for UI. Only one CPU-heavy render on a 3GB Windows PC.
    from . import render_storage
    with _render_resource_slot(jid,cancel_event), render_storage.defer_on_disk_full():
        render_storage.check_available(DATA,files,seconds,os.environ.get("CORTALIVE_MIN_FREE_GB"))
        if cancel_event is not None and cancel_event.is_set():return None
        cid=clip_id or uuid.uuid4().hex
        if not re.fullmatch(r"[a-f0-9]{32}",cid):raise ValueError("ID de clipe inválido")
        if story_part is None:
            dest=DATA/('edits' if edit_parent else 'clips');dest.mkdir(exist_ok=True)
            scratch=DATA/'temp'/cid;scratch.mkdir(parents=True,exist_ok=True)
            output=dest/(cid+'.mp4')
        else:
            scratch=Path(tempfile.mkdtemp(prefix='.render-',dir=story_part.parent))
            output=story_part
        listfile=scratch/'concat.txt'
        def escfile(x):return str(x.resolve()).replace('\\','/').replace("'","'\\''")
        intermediate=scratch/'joined.mkv'
        try:
            listfile.write_text(''.join("file '"+escfile(p)+"'\n" for p in files),encoding='utf-8')
            from . import render_queue_v28 as queue
            phase_started=time.monotonic();queue.update_progress(8,'Unindo blocos da gravação')
            _render_log(jid,'concat','start')
            r=subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-nostdin','-y','-f','concat','-safe','0','-i',str(listfile),'-c','copy',str(intermediate)],capture_output=True,text=True,timeout=120)
            if r.returncode:raise RuntimeError('Não foi possível unir blocos: '+r.stderr[-220:])
            available=check_media(intermediate)
            _render_log(jid,'concat','complete',time.monotonic()-phase_started)
            if available<5:raise RuntimeError('Material insuficiente para corte')
            from .clip_reedit import EXTENSIONS, EditSourceUnavailable, MISSING_TAIL
            extending=bool(edit_parent and edit_mode in EXTENSIONS)
            start=min(max(0,offset),max(0,available-5))
            if extending and (seconds>600 or abs(start-offset)>.05 or available-start<seconds-.35):
                raise EditSourceUnavailable(MISSING_TAIL)
            duration=min(600 if edit_parent else MAX_STORY_SECONDS,seconds,available-start)
            if story_part is not None and (abs(start-offset)>.05 or abs(duration-seconds)>.25):
                raise ValueError('Fonte incompleta para parte privada')
            if editorial_analysis and priority=='auto' and abs(duration-seconds)<.25:
                selected=dynamic_layout.contextual_end(editorial_analysis,duration,score)
                if selected<duration:
                    semantic=dynamic_layout.validate_context([dict(item,end=min(item['end'],selected)) for item in semantic if item['start']<selected],selected)
                    duration=selected
                    _render_log(jid,'editorial_end','complete',reason=f'{seconds:.2f}->{duration:.2f}')

            # Speech is transcribed from a temporary audio-only WAV, before encoding
            # so adding subtitles does not unnecessarily re-encode the MP4 twice.
            wav=scratch/'speech.wav'
            phase_started=time.monotonic();queue.update_progress(18,'Extraindo áudio para análise')
            _render_log(jid,'audio_extract','start')
            has_audio=subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-nostdin','-y','-ss',f"{start:.6f}",'-i',str(intermediate),'-t',f"{duration:.6f}",'-vn','-ac','1','-ar','16000',str(wav)],capture_output=True,timeout=55).returncode==0
            _render_log(jid,'audio_extract','complete' if has_audio and wav.exists() else 'unavailable',time.monotonic()-phase_started)
            phase_started=time.monotonic();queue.update_progress(24,'Transcrevendo áudio em português')
            _render_log(jid,'transcription','start')
            if variant:
                lines=clip_variants.speech_lines((variant_manifest or {}).get('variant_speech'),duration)
            else:
                lines=transcribe(wav,jid=jid,cancel_event=cancel_event) if has_audio and wav.exists() else []
            transcription_reason=(TRANSCRIPTION_LAST_ERROR or ('nenhuma fala reconhecida' if has_audio else 'faixa de áudio ausente')) if not lines else None
            _render_log(jid,'transcription','complete',time.monotonic()-phase_started,transcription_reason)
            if story_part is None and priority=='auto' and not edit_parent and not manual and lines:
                # A strong, measured continuation at the five-minute boundary
                # is a veto, not a reason to export a falsely finished story.
                if output_window is not None and duration>=295:
                    from . import story_pending
                    pending=story_pending.detect([line[:3] for line in lines],duration)
                    if pending is not None:
                        try:
                            if story_pending.defer(DATA,jid,cid,files,start,duration,score,pending):
                                output_window['deferred_story']=True
                                _render_log(jid,'story_boundary','waiting_continuation',reason='intenção repetida e nova ação ainda por realizar')
                                return None
                        except (OSError,ValueError,TypeError) as exc:
                            _render_log(jid,'story_boundary','defer_unavailable',reason=type(exc).__name__)
                from .story_end_review import infer_spoken_end
                end=infer_spoken_end([line[:3] for line in lines],duration)
                if end is not None and 27<=end<=duration-12:
                    _render_log(jid,'story_end_full_asr','confirmed',reason=f'{duration:.1f}s -> {end:.1f}s')
                    duration=end
                    lines=[(a,min(b,end),*rest) for a,b,*rest in lines if a<end]
                    semantic=dynamic_layout.validate_context([dict(item,end=min(item['end'],end)) for item in semantic if item['start']<end],end)
            if priority=='auto' and opening_enabled and not edit_parent and not manual and has_audio and lines:
                from .clip_opening import choose_opening,replace_audio_opening,shifted_context
                queue.update_progress(35,'Comparando abertura original e curta')
                delta=choose_opening(intermediate,wav,lines,start,duration,editorial_analysis,
                                     stop=lambda:queue.manual_pending() or bool(cancel_event and cancel_event.is_set()))
                if delta and replace_audio_opening(wav,delta):
                    opening_delta=delta
                    start+=delta;duration-=delta
                    lines=[(max(0.,x[0]-delta),max(0.,x[1]-delta),*x[2:]) for x in lines if x[1]>delta]
                    semantic=shifted_context(semantic,delta,duration)
                    _render_log(jid,'opening_review','shorter',reason=f'{delta:.1f}s iniciais estáticos e silenciosos')
                else:
                    _render_log(jid,'opening_review','original')
            if variant=='auto_abertura' and has_audio and lines:
                from .clip_opening import choose_opening,replace_audio_opening
                delta=choose_opening(intermediate,wav,lines,start,duration,stop=yield_variant)
                if delta and replace_audio_opening(wav,delta):
                    start+=delta;duration-=delta
                    lines=[(max(0.,x[0]-delta),max(0.,x[1]-delta),*x[2:]) for x in lines if x[1]>delta]
            if ((priority=='auto' and queue.manual_pending()) or yield_variant()):return None
            phase_started=time.monotonic();queue.update_progress(40,'Analisando enquadramento')
            _render_log(jid,'framing','start')
            layout=qry('SELECT camera FROM layouts WHERE job_id=?',(jid,),True)
            from . import dynamic_layout
            from .layout_v3 import video_size
            configured_mode=dynamic_layout.normalize_preference((layout or {}).get('camera','auto'))
            mode=clip_variants.FRAMING.get(variant,configured_mode) if variant else ('layout_'+edit_mode if edit_parent and not extending else configured_mode)
            source_width,source_height=video_size(intermediate)
            candidates=[];box=None
            composition_samples=[]
            from . import adaptive_composition
            try:
                if source_width>=source_height:
                    window=min(8,duration)
                    for sample_offset in sorted(set((0.,max(0.,(duration-window)/2),max(0.,duration-window)))):
                        if yield_variant() or (cancel_event is not None and cancel_event.is_set()):return None
                        candidate=camera_for_render(files,intermediate,start+sample_offset,window)
                        if candidate and not any(max(abs(a-b) for a,b in zip(candidate[3:7],c[3:7]))<.035 for c in candidates):candidates.append(candidate)
                if semantic_override is None and not edit_parent and clip_id and mode=='auto' and not semantic:
                    state,late=dynamic_layout.read_source_context(home,clip_id,files,offset,seconds)
                    if late:
                        semantic=shifted_context(late,opening_delta,duration) if opening_delta else late
                        _render_log(jid,'semantic_layout','late_ready')
                scene_plan=dynamic_layout.analyze(intermediate,start,duration,candidates,lines,mode,cancel_event,audio_path=wav if has_audio else None,context=semantic if (abs(duration+opening_delta-seconds)<.25 or editorial_analysis is not None) and abs(start-offset-opening_delta)<.05 else None,composition_samples=composition_samples if mode=='auto' else None)
                # Speaker classification uses actual current scene geometry.
                first=next((sc.camera for sc in scene_plan if sc.camera),())
                if first:
                    x,y,w,h=first;box=('left' if x+w/2<.5 else 'right',x+w/2,y+h/2,x,y,w,h)
                _render_log(jid,'dynamic_layout','complete',reason=','.join(sc.mode for sc in scene_plan))
            except InterruptedError:return None
            except Exception as exc:
                scene_plan=[dynamic_layout.Scene(0,duration,'content',preserve=True)]
                _render_log(jid,'dynamic_layout','fallback',reason=type(exc).__name__)
            if mode=='auto' and not edit_parent and not variant:
                try:
                    stable=dynamic_layout.stabilize_framed_inset(scene_plan,composition_samples,source_width,source_height,proof_only=True)
                    if stable is not None:
                        scene_plan=stable
                        _render_log(jid,'framing_inset_guard','stationary_four_edges',reason='camera e quatro bordas localmente verificadas')
                    scene_plan=adaptive_composition.apply(scene_plan,composition_samples,source_width,source_height,source=intermediate,source_start=start,cancel_event=cancel_event)
                    _render_log(jid,'adaptive_composition','complete',reason=f'focused={sum(bool(s.main_crop) for s in scene_plan)}, desktop_pairs={sum(bool(s.content_panels) for s in scene_plan)}')
                except InterruptedError:return None
                except Exception as exc:
                    _render_log(jid,'adaptive_composition','fallback',reason=type(exc).__name__)
            # Primary automatic layout remains; only validate the finished MP4.
            review_auto=mode=='auto' and not edit_parent and not variant
            if review_auto:
                from . import framing_review
                unguarded=scene_plan
                composition_samples=dynamic_layout.supplement_camera_samples(intermediate,start,scene_plan,composition_samples,cancel_event)
                stable=dynamic_layout.stabilize_framed_inset(scene_plan,composition_samples,source_width,source_height,proof_only=True)
                scene_plan=stable if stable is not None else dynamic_layout.protect_camera_pixels(scene_plan,composition_samples)
                try:
                    scene_plan=adaptive_composition.refocus_guarded(scene_plan,composition_samples,source_width,source_height,cancel_event)
                    _render_log(jid,'framing_refocus','complete',reason=f'focused={sum(bool(s.main_crop) for s in scene_plan)}')
                except InterruptedError:return None
                except Exception as exc:_render_log(jid,'framing_refocus','fallback',reason=type(exc).__name__)
                sections=len(scene_plan)
                scene_plan=dynamic_layout.stabilize_native_duo(scene_plan)
                if len(scene_plan)<sections:
                    _render_log(jid,'framing_stability','merged',reason=f'{sections}->{len(scene_plan)}')
                if sum(s.end-s.start for s in scene_plan if s.camera)<sum(s.end-s.start for s in unguarded if s.camera)-1:
                    _render_log(jid,'framing_inset_guard','main_scene_selected',reason='câmera separada sem confirmação visual ou vazia')
            _render_log(jid,'framing','complete',time.monotonic()-phase_started)
            if lines and not variant:
                from .speaker import classify
                tick=time.monotonic()
                lines=classify(intermediate,lines,box,start=start,budget=22.,stop=lambda:bool(cancel_event and cancel_event.is_set()))
                _render_log(jid,'speaker_title','complete',time.monotonic()-tick)
            logo=ASSETS/'clipesdss_logo.png'
            if logo.is_file():shutil.copy2(logo,scratch/'logo.png')
            brand_strip=ASSETS/'brand_strip.png'
            if brand_strip.is_file():shutil.copy2(brand_strip,scratch/'brand_strip.png')
            title=smart_title(lines,manual)
            source=qry('SELECT * FROM channel_streams WHERE job_id=? ORDER BY detected_at DESC LIMIT 1',(jid,),True)
            parent=qry('SELECT url,platform FROM jobs WHERE id=?',(jid,),True)
            source_meta=resolve_clip_source(source,(parent or {}).get('url',''),(parent or {}).get('platform',''))
            if not lines and title in ('Destaque de áudio da transmissão','Momento marcado por você') and source_meta['source_name']:
                title=(source_meta['source_name']+' · '+('Momento marcado' if manual else 'Trecho da live'))[:90]
            if manual and manual_story_meta:
                from .manual_story import part_title
                title=part_title(title,*manual_story_meta)
            if not edit_parent and mode=='auto' and learned_layout(source_meta['source_name'],source_meta['source_platform'])=='reaction':
                from dataclasses import replace
                scene_plan=[replace(sc,mode='reaction') if sc.mode=='reaction_large' else sc for sc in scene_plan]
            from . import molduras
            try:
                frame_style=molduras.prepare(DATA,ASSETS,scratch,cid,bool(edit_parent))
            except (OSError,sqlite3.Error,ValueError) as exc:
                frame_style=None
                _render_log(jid,'moldura','asset_fallback',reason=type(exc).__name__)
            if frame_style:_render_log(jid,'moldura','selected',reason=frame_style)
            def scene_filters(plan):
                if frame_style:
                    dynamic_layout.make_channel_labels(scratch,plan,source_meta['source_name'])
                else:
                    dynamic_layout.make_brand(ASSETS,scratch,plan,source_meta['source_name'],None)
                base=dynamic_layout.graph(plan,source_width,source_height,subtitles=False,moldura=bool(frame_style))
                return clip_variants.style_graph(base,variant)
            filters=scene_filters(scene_plan)
            from . import render_queue_v28 as queue
            mobile=Path('/data/data/com.termux/files/usr/bin/ffmpeg').is_file()
            staged=scratch/'fast-render.mp4'
            progress=scratch/'ffmpeg-progress.txt'
            errorlog=scratch/'ffmpeg-error.log'
            def encode(hardware=False):
                staged.unlink(missing_ok=True)
                progress.unlink(missing_ok=True)
                cmd=['ffmpeg','-hide_banner','-loglevel','error','-nostdin','-y',
                     '-stats_period','2','-progress',str(progress),
                     '-ss',f"{start:.6f}",'-i',str(intermediate),'-t',f"{duration:.6f}",
                     '-filter_complex_threads',('1' if filter_complex_threads==1 else '2'),'-filter_complex',filters,'-map','[out]','-map','0:a:0?',
                     '-r','24']
                if hardware:
                    cmd+=['-c:v','h264_mediacodec','-pix_fmt','nv12','-b:v','1900k']
                else:
                    cmd+=['-c:v','libx264','-preset','ultrafast','-crf','24',
                          '-threads','3','-pix_fmt','yuv420p']
                    if duration>300:cmd+=['-maxrate','4200k','-bufsize','8400k']
                cmd+=['-c:a','aac','-b:a','128k','-movflags','+faststart',str(staged)]
                with errorlog.open('ab') as log:
                    proc=subprocess.Popen(cmd,cwd=scratch,stdout=subprocess.DEVNULL,stderr=log)
                    budget=render_storage.EncodeBudget(time.monotonic(),duration)
                    ratio=0.
                    while proc.poll() is None:
                        if cancel_event is not None and cancel_event.is_set():
                            proc.terminate()
                            try:proc.wait(timeout=6)
                            except subprocess.TimeoutExpired:proc.kill()
                            return 'cancelled'
                        if ((priority=='auto' and queue.manual_pending()) or yield_variant()):
                            proc.terminate()
                            try:proc.wait(timeout=6)
                            except subprocess.TimeoutExpired:proc.kill()
                            return 'interrupted'
                        if progress.exists():
                            try:
                                lines_p=re.findall(r'out_time_us=(\d+)',progress.read_text(errors='ignore'))
                                if lines_p:
                                    ratio=int(lines_p[-1])/max(1,duration*1000000)
                                    percent=round(100*ratio)
                                    queue.update_progress(min(95,60+round(percent*.35)),'Codificando vídeo')
                            except OSError:pass
                        if budget.expired(time.monotonic(),ratio):
                            proc.terminate()
                            try:proc.wait(timeout=6)
                            except subprocess.TimeoutExpired:
                                proc.kill()
                                proc.wait(timeout=6)
                            return 'timeout'
                        time.sleep(2)
                    if cancel_event is not None and cancel_event.is_set():return 'cancelled'
                    if proc.returncode and errorlog.exists():
                        with errorlog.open('rb') as err:
                            err.seek(max(0,errorlog.stat().st_size-8192))
                            diagnostic=err.read(8192).decode(errors='replace')
                        if render_storage.disk_full(RuntimeError(diagnostic)):
                            raise RuntimeError(diagnostic)
                    return proc.returncode
            if cancel_event is not None and cancel_event.is_set():return None
            phase_started=time.monotonic();queue.update_progress(60,'Codificando vídeo')
            _render_log(jid,'encode','start')
            result=encode(mobile)
            if result in ('interrupted','cancelled'):
                _render_log(jid,'encode',result,time.monotonic()-phase_started)
                return None
            if result!=0 and mobile:
                _render_log(jid,'encode','hardware_fallback',time.monotonic()-phase_started)
                phase_started=time.monotonic();result=encode(False)
            if result in ('interrupted','cancelled'):return None
            if frame_style and (result!=0 or check_media(staged)<2):
                # A corrupt package must never stop a new clip reaching the app.
                # Retry the SAME geometry using the previous brand, not a new crop.
                _render_log(jid,'moldura','encode_fallback',reason=frame_style)
                frame_style=None
                filters=scene_filters(scene_plan);result=encode(False)
            if result in ('interrupted','cancelled'):return None
            if scene_plan and (result!=0 or check_media(staged)<2):
                _render_log(jid,'dynamic_layout','encode_fallback')
                scene_plan=[dynamic_layout.Scene(0,duration,'content',preserve=True)];filters=scene_filters(scene_plan);result=encode(False)
            if result in ('interrupted','cancelled'):return None
            if result!=0 or check_media(staged)<2:
                detail=errorlog.read_text(errors='replace').strip().splitlines()
                reason=' | '.join(detail[-4:])[-600:] if detail else 'vídeo inválido ou tempo limite'
                if result=='timeout':raise TimeoutError('Tempo limite ao exportar em 9:16')
                raise RuntimeError('Falha ao exportar em 9:16: '+reason)
            if cancel_event is not None and cancel_event.is_set():return None
            queue.update_progress(95,'Verificando qualidade do vídeo')
            issue=dynamic_layout.output_quality(staged,scene_plan,duration,moldura=bool(frame_style))
            if issue:
                _render_log(jid,'visual_quality','retry',reason=issue)
                # Retry the failed automatic panel span first, retaining
                # valid reactions. The former full-frame retry remains the
                # fallback; every re-encode goes through the original QA.
                automatic=priority=='auto' and not manual and not edit_parent and not variant
                panel_retry=automatic and mode=='auto' and issue=='BLACK_PANEL'
                full_plan=[dynamic_layout.Scene(0,duration,'content',preserve=True)]
                scene_plan=dynamic_layout.quality_retry_plan(scene_plan,duration,issue,mode,automatic=automatic,
                                                            staged=staged,source=intermediate,start=start,moldura=bool(frame_style))
                full_frame_retry=panel_retry and scene_plan==full_plan
                if panel_retry:
                    _render_log(jid,'visual_quality','full_frame_retry' if full_frame_retry else 'localized_panel_retry',reason=issue)
                for attempt in range(2 if panel_retry and not full_frame_retry else 1):
                    if review_auto:scene_plan=dynamic_layout.protect_camera_pixels(scene_plan,composition_samples)
                    filters=scene_filters(scene_plan);result=encode(False)
                    if result in ('interrupted','cancelled'):return None
                    if result=='timeout':raise TimeoutError('Tempo limite ao validar a reexportação em 9:16')
                    if result!=0 or check_media(staged)<2:raise RuntimeError('QUALITY_REENCODE_FAILED')
                    issue=dynamic_layout.output_quality(staged,scene_plan,duration,moldura=bool(frame_style),
                                                        compression_still_check=panel_retry,
                                                        foreground_source=(source_width,source_height) if panel_retry else None)
                    if not issue:break
                    if not panel_retry or full_frame_retry:break
                    scene_plan=full_plan;full_frame_retry=True
                    _render_log(jid,'visual_quality','full_frame_retry',reason=issue)
                if issue:raise RuntimeError('Qualidade visual reprovada: '+issue)
            _render_log(jid,'visual_quality','complete')
            # Final independent review: compare the finished portrait with
            # the ORIGINAL source, not only plan metadata or black pixels.
            framing_receipt=None
            if review_auto:
                from . import clip_review_agents as agents
                attempts=[];agents.new_attempt(scene_plan,attempts)
                initial_frames=agents.inspect(staged,duration)
                corrected_geometry=False;visual_candidate_only=False;kept_original=False
                queue.update_progress(96,'Revisão final do enquadramento')
                try:
                    bad,stats=framing_review.review_output(dynamic_layout,intermediate,staged,start,duration,scene_plan,source_width,source_height,cancel_event)
                    semantic=stats.get('semantic_plan')
                    if not bad and not semantic:
                        proposed=agents.suggest(dynamic_layout,adaptive_composition,scene_plan,initial_frames,stats.get('source_samples',()),source_width,source_height)
                        if proposed:
                            semantic=proposed;visual_candidate_only=True
                            _render_log(jid,'framing_agents','source_based_retry',reason='Director -> Editor: narrow output and new measured composition')
                    if stats.get('unproven_inset'):_render_log(jid,'framing_inset_guard','unverified_rejected',reason='sem prova da câmera separada')
                    _render_log(jid,'framing_review_output','mismatch' if bad or semantic else ('complete' if stats['samples'] else 'unverified'),
                                reason=f"samples={stats['samples']}, unknown={stats['unknown']}, issues={len(bad)}, camera_switch={bool(semantic)}")
                    if bad or semantic:
                        initial_plan=scene_plan;initial_stats=stats;initial_bad=tuple(bad);review_warning=None
                        backup_output=scratch/'pre-visual-candidate.mp4'
                        os.link(staged,backup_output)
                        if semantic:
                            # Carry native source evidence into the retry so a
                            # proven small webcam isn't discarded a second time.
                            if stats.get('source_samples'):
                                merged={round(t,3):(t,fs,g) for t,fs,g in composition_samples}
                                for t,fs,g in stats['source_samples']:
                                    prior=merged.get(round(t,3))
                                    merged[round(t,3)]=(t,fs or (prior[1] if prior else ()),g)
                                composition_samples=[merged[t] for t in sorted(merged)]
                            prior_plan=scene_plan
                            try:scene_plan=adaptive_composition.apply(semantic,composition_samples,source_width,source_height,source=intermediate,source_start=start,cancel_event=cancel_event)
                            except InterruptedError:return None
                            except Exception:scene_plan=semantic
                            first_bad=tuple(i for i,s in enumerate(scene_plan) if s.camera and (not (stats.get('native_bounds') or stats.get('empty_camera')) or any(p.camera!=s.camera and p.start<s.end and p.end>s.start for p in prior_plan)))
                            _render_log(jid,'framing_review_output','camera_switch_retry',reason=','.join(s.mode for s in scene_plan))
                        else:
                            first_bad=tuple(bad)
                            scene_plan=framing_review.safer_retry(scene_plan,bad)
                        stable=dynamic_layout.stabilize_framed_inset(scene_plan,composition_samples,source_width,source_height,proof_only=True)
                        scene_plan=stable if stable is not None else dynamic_layout.protect_camera_pixels(scene_plan,composition_samples)
                        # Preserve first_bad scene indices during the independent retry.
                        refocused=[]
                        for sc in scene_plan:
                            try:fixed=adaptive_composition.refocus_guarded([sc],composition_samples,source_width,source_height,cancel_event) if not sc.camera else [sc]
                            except InterruptedError:return None
                            except Exception:fixed=[sc]
                            refocused.append(fixed[0] if len(fixed)==1 and fixed[0].start==sc.start and fixed[0].end==sc.end else sc)
                        scene_plan=refocused
                        if not agents.new_attempt(scene_plan,attempts):
                            _render_log(jid,'framing_agents','duplicate_retry_blocked',reason='Supervisor: identical geometry already rendered')
                            disposition=agents.review_disposition(initial_bad,initial_stats,[],{},True,duplicate=True)
                            if disposition=='block':raise RuntimeError('FRAMING_REVIEW_NO_NEW_GEOMETRY')
                            review_warning='duplicate_geometry'
                            kept_original=True
                        if not kept_original:
                            corrected_geometry=True
                            filters=scene_filters(scene_plan);result=encode(False)
                            if result in ('interrupted','cancelled'):return None
                            if result=='timeout':raise TimeoutError('Tempo limite ao corrigir enquadramento')
                            if result!=0 or check_media(staged)<2:raise RuntimeError('QUALITY_REENCODE_FAILED')
                            issue=dynamic_layout.output_quality(staged,scene_plan,duration,moldura=bool(frame_style),
                                                                compression_still_check=True,foreground_source=(source_width,source_height))
                            if issue:raise RuntimeError('Qualidade visual reprovada: '+issue)
                            bad,stats=framing_review.review_output(dynamic_layout,intermediate,staged,start,duration,scene_plan,source_width,source_height,cancel_event)
                            scores=stats.get('scores',{})
                            retry_failed=bool(bad or stats.get('semantic_plan') or any(len(scores.get(k,()))<3 or sum(v>=.25 for v in scores.get(k,()))<2 for k in first_bad))
                            disposition=agents.review_disposition(initial_bad,initial_stats,bad,stats,retry_failed)
                            if disposition=='block':raise RuntimeError('FRAMING_REVIEW_MISMATCH')
                            if disposition=='original':
                                review_warning='framing_disagreement'
                                kept_original=True
                            elif disposition=='candidate_warning':
                                review_warning='framing_disagreement'
                            else:_render_log(jid,'framing_review_output','corrected' if stats['samples'] else 'unverified',reason=f"samples={stats['samples']}")
                        if kept_original or visual_candidate_only:
                            candidate_frames=agents.inspect(staged,duration) if corrected_geometry else initial_frames
                            if kept_original or agents.suspect(candidate_frames)>=agents.suspect(initial_frames) or any(r['state'].endswith('UNCERTAIN') for r in candidate_frames):
                                # A heuristic narrow signal alone does not justify
                                # replacing a version with no proven improvement.
                                os.replace(backup_output,staged)
                                scene_plan=initial_plan;stats=initial_stats;corrected_geometry=False;kept_original=True
                                _render_log(jid,'framing_agents','kept_original',reason='Supervisor: candidate did not improve verified framing')
                            else:backup_output.unlink(missing_ok=True)
                        if review_warning:
                            stats=dict(stats,review_warning=review_warning)
                            _render_log(jid,'framing_review_output','warning_deliver',reason=review_warning)
                        backup_output.unlink(missing_ok=True)
                    final_frames=agents.inspect(staged,duration) if corrected_geometry else initial_frames
                    framing_receipt=agents.receipt(scene_plan,initial_frames,final_frames,stats,attempts,correction=corrected_geometry)
                    framing_receipt.update(clip_id=cid,sha256=agents.file_digest(staged),duration=round(duration,3))
                    _render_log(jid,'framing_agents',framing_receipt['state'],reason=f"clip={cid}, attempts={len(attempts)}, narrow={framing_receipt['initial_narrow']}->{framing_receipt['final_narrow']}")
                except InterruptedError:return None
            if story_part is not None:
                if abs(check_media(staged)-seconds)>.3:
                    raise RuntimeError('Duração inválida na parte privada')
                if cancel_event is not None and cancel_event.is_set():return None
                os.link(staged,output)
                if output_window is not None:
                    output_window.update(title=title, transcript=' '.join(x[2] for x in lines).strip(),
                                         duration=check_media(output),
                                         variant_speech=clip_variants.speech_lines(lines,duration),
                                         moldura=frame_style,framing_receipt=framing_receipt)
                return cid
            if edit_parent:
                with LOCK:
                    if not qry('SELECT id FROM clips WHERE id=?',(edit_parent,),True):return None
                    if abs(check_media(staged)-duration)>.5:raise RuntimeError('Duração da versão alternativa inválida')
                    staged.replace(output)
                    exe("UPDATE clip_edits SET state='done',error='',updated=? WHERE id=?",(time.time(),cid))
                return cid
            from publisher_local.export_registry import clip_deleted
            from .vps_inbox_server import LIMIT as delivery_limit
            if duration>300 and (staged.stat().st_size>delivery_limit or check_media(staged)>MAX_STORY_SECONDS+.3):
                raise RuntimeError('Limite de entrega ou duração excedido; fonte preservada')
            with LOCK:
                if clip_deleted(DATA,cid):raise ValueError('Clipe excluído definitivamente')
                staged.replace(output)
                _render_log(jid,'encode','complete',time.monotonic()-phase_started)
                text=' '.join(x[2] for x in lines).strip()
                true_duration=check_media(output)
                if true_duration<2 or true_duration>MAX_STORY_SECONDS+.3:raise RuntimeError('Duração do arquivo inválida')
                from .clip_series import source_position
                position, connection = source_position(DATA/'sessions'/jid, files, start)
                queue.update_progress(96,'Salvando clipe e transcrição')
                phase_started=time.monotonic();_render_log(jid,'persist','start')
                manifest=None
                try:
                    folder=(DATA/'sessions'/jid).resolve()
                    originals=[]
                    for f in files:
                        f=Path(f)
                        if f.is_symlink() or not f.resolve(strict=True).is_relative_to(folder):raise ValueError('fonte não gerenciada')
                        st=f.stat();originals.append({'path':str(f.resolve()),'size':st.st_size,'mtime_ns':st.st_mtime_ns})
                    manifest={'job_id':jid,'files':originals,'offset':start,'duration':duration,'available':available}
                    if frame_style:manifest['moldura']=frame_style
                    if framing_receipt:
                        manifest['framing_receipt']=framing_receipt
                        if framing_receipt['state']=='NEEDS_VISUAL_REVIEW':manifest['framing_review_hold_until']=time.time()+7200
                    # Every final clip needs time-aligned speech for independent review.
                    manifest['variant_speech']=clip_variants.speech_lines(lines,duration)
                except (OSError,ValueError):pass
                try:
                    from contextlib import closing
                    with closing(db()) as conn,conn:
                        conn.execute('INSERT INTO clips (id,job_id,filename,title,score,duration,created,transcript,source_channel_id,source_name,source_platform,source_stream_id,source_date,sequence_start,sequence_connection,capture_accepted) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                            (cid,jid,output.name,title,round(score,1),round(true_duration,1),time.time(),text[:10000],
                             source_meta['source_channel_id'],source_meta['source_name'],source_meta['source_platform'],
                             source_meta['source_stream_id'],source_meta['source_date'],position,connection,1))
                        if manifest:
                            conn.execute('INSERT OR REPLACE INTO clip_originals VALUES(?,?)',(cid,json.dumps(manifest)))
                except BaseException:
                    output.unlink(missing_ok=True);raise
                _render_log(jid,'persist','complete',time.monotonic()-phase_started)
                queue.update_progress(100,'Corte salvo')
                if output_window is not None:output_window['opening_trim']=opening_delta
                return cid
        finally:shutil.rmtree(scratch,ignore_errors=True)


def render_confirmed_story(jid,cid,segments,left,right,score,*,probes,available,manual=False,cancel_event=None,bounded=False):
    """Internal renderer for one verified, uninterrupted source interval."""
    if not all(isinstance(x,str) and re.fullmatch(r'[a-f0-9]{32}',x) for x in (jid,cid)):
        raise ValueError('ID de história inválido')
    if not(math.isfinite(score) and 0<=score<=100):
        raise ValueError('Nota inválida')
    from . import context_v27,story_single,render_queue_v28 as queue
    from .disk_guard import minimum_free_gb_from_environment
    from publisher_local.export_registry import clip_deleted
    if not math.isfinite(right) or not 0<right-left<=context_v27.MAX_STORY_SECONDS+.002:return None
    if bounded:
        if probes or abs(right-left-context_v27.MAX_STORY_SECONDS)>.002 or available<right:return None
    else:
        resolved=story_single.confirmed_end(probes,left,available)
        if resolved is None or abs(resolved-right)>.002:return None
    blocks=[];cursor=0.
    for seg in segments:
        nxt=cursor+float(seg['dur'])
        blocks.append((cursor,nxt,seg.get('connection')))
        cursor=nxt
        if cursor>=right:break
    if not story_single.contiguous(blocks,left,right):
        raise ValueError('A captura tem uma interrupção nesta história')
    full=context_v27.story_slice(segments,left,right)
    if full is None:raise ValueError('Fonte indisponível')
    files,offset,duration=full
    folder=(DATA/'sessions'/jid).resolve()
    def identities():
        result=[]
        for p in files:
            if p.is_symlink() or not p.resolve(strict=True).is_relative_to(folder):
                raise ValueError('Fonte não gerenciada')
            st=p.stat()
            result.append({'path':str(p.resolve()),'size':st.st_size,'mtime_ns':st.st_mtime_ns})
        return result
    originals=identities()
    def stopped():
        return bool(cancel_event and cancel_event.is_set()) or (not manual and queue.manual_pending())
    if stopped():return None
    root=DATA/'temp'/'long-stories'
    root.mkdir(parents=True,exist_ok=True,mode=0o700)
    if root.is_symlink():raise ValueError('Pasta privada inválida')
    meta=[]
    with tempfile.TemporaryDirectory(prefix=cid+'-',dir=root) as work:
        private=Path(work)/'story.mp4'
        def render(a,b,p):
            original=context_v27.story_slice(segments,a,b)
            if original is None:raise ValueError('Parte da história indisponível')
            ff,oo,dd=original
            detail={}
            result=render_clip(jid,ff,score,offset=oo,seconds=dd,manual=manual,
                              priority='manual' if manual else 'auto',cancel_event=cancel_event,
                              clip_id=cid,output_window=detail,story_part=p)
            if result is None:raise InterruptedError('Renderização interrompida; nenhum corte exposto')
            meta.append(detail)
        reserve=int(minimum_free_gb_from_environment(os.environ.get('CORTALIVE_MIN_FREE_GB'))*1024**3)
        try:
            elapsed=story_single.render_one_story(private,left,right,render,reserve_bytes=reserve,stop=stopped)
        except InterruptedError:return None
        if stopped():return None
        from .vps_inbox_server import LIMIT as delivery_limit
        try:
            if private.stat().st_size>delivery_limit:
                with _render_resource_slot(jid,cancel_event):
                    story_single.fit_transport(private,delivery_limit,stop=stopped,reserve_bytes=reserve)
        except InterruptedError:
            return None
        _,profile=story_single._probe_video(private)
        if not 0<private.stat().st_size<=delivery_limit or not any(s[0]=='audio' for s in profile):
            raise ValueError('A história inteira ainda não atende ao transporte; original preservado')
        if identities()!=originals:raise ValueError('Original mudou enquanto o vídeo era criado')
        from .clip_series import source_position
        position,connection=source_position(folder,files,offset)
        if position is None or abs(position-left)>.2 or connection!=blocks[next(i for i,x in enumerate(blocks) if x[0]<=left<x[1])][2]:
            raise ValueError('Posição da história não confirmada')
        source=qry('SELECT * FROM channel_streams WHERE job_id=? ORDER BY detected_at DESC LIMIT 1',(jid,),True)
        parent=qry('SELECT url,platform FROM jobs WHERE id=?',(jid,),True)
        if not parent:raise ValueError('Gravação não cadastrada')
        src=resolve_clip_source(source,parent['url'],parent['platform'])
        transcript=' '.join(x.get('transcript','') for x in meta).strip()[:10000]
        title=next((x['title'] for x in meta if x.get('transcript') and x.get('title')),meta[0]['title'])
        manifest={'job_id':jid,'files':originals,'offset':offset,'duration':duration,
                  'available':available,'single_story':True,'bounded_story':bool(bounded)}
        from . import clip_variants
        manifest['variant_speech']=clip_variants.merge_story_speech(meta, elapsed)
        receipts=[x.get('framing_receipt') for x in meta]
        if receipts and all(receipts):
            from . import clip_review_agents as agents
            final_samples=agents.inspect(private,elapsed)
            verified=all(r['state']=='VISUAL_SAMPLES_VERIFIED' for r in receipts) and len(final_samples)==6 and agents.suspect(final_samples)<4 and all(not r['state'].endswith('UNCERTAIN') for r in final_samples)
            manifest['framing_receipt']={'version':agents.VERSION,'state':'VISUAL_SAMPLES_VERIFIED' if verified else 'NEEDS_VISUAL_REVIEW','parts':receipts,'frames':final_samples,'clip_id':cid,'sha256':agents.file_digest(private),'duration':round(elapsed,3),'publish_authorized':False}
            if not verified:manifest['framing_review_hold_until']=time.time()+7200
        styles={x.get('moldura') for x in meta}
        if len(styles)>1:raise ValueError('A moldura mudou no meio da história')
        if next(iter(styles)):manifest['moldura']=next(iter(styles))
        dest=DATA/'clips'
        dest.mkdir(exist_ok=True)
        output=dest/(cid+'.mp4')
        from contextlib import closing
        with LOCK:
            if clip_deleted(DATA,cid):raise ValueError('Clipe excluído definitivamente')
            if qry('SELECT id FROM clips WHERE id=?',(cid,),True):return cid
            if stopped():return None
            linked=False
            try:
                with closing(db()) as conn,conn:
                    conn.execute('INSERT INTO clips (id,job_id,filename,title,score,duration,created,transcript,source_channel_id,source_name,source_platform,source_stream_id,source_date,sequence_start,sequence_connection,capture_accepted) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                                 (cid,jid,output.name,title,round(score,1),round(elapsed,1),time.time(),transcript,
                                  src['source_channel_id'],src['source_name'],src['source_platform'],
                                  src['source_stream_id'],src['source_date'],position,connection,1))
                    conn.execute('INSERT INTO clip_originals VALUES (?,?)',(cid,json.dumps(manifest)))
                    os.link(private,output);linked=True
                    fd=os.open(dest,os.O_RDONLY|os.O_DIRECTORY)
                    try:os.fsync(fd)
                    finally:os.close(fd)
            except BaseException:
                if linked:output.unlink(missing_ok=True)
                raise
        return cid

def find_source(url):
    """Prefer streamlink for live continuity, fall back to yt-dlp for platform changes."""
    if importlib.util.find_spec('streamlink') is not None:
        return [sys.executable,'-m','streamlink','--stdout','--retry-open','2','--stream-timeout','20','--stream-segment-timeout','10',url,'1080p,720p,best'], True
    if importlib.util.find_spec('yt_dlp') is not None or shutil.which('yt-dlp'):
        runner=[sys.executable,'-m','yt_dlp'] if importlib.util.find_spec('yt_dlp') is not None else ['yt-dlp']
        r=subprocess.run(runner+['--no-playlist','--match-filter','is_live','--socket-timeout','10','--retries','0','-g','-f','b',url],capture_output=True,text=True,timeout=20)
        if r.returncode:raise RuntimeError('Fonte indisponível: '+r.stderr.strip()[-250:])
        stream=next((x.strip() for x in r.stdout.splitlines() if x.startswith('https://')),None)
        if not stream:raise RuntimeError('Nenhuma mídia acessível nesta transmissão')
        return stream,False
    raise RuntimeError('Instale streamlink ou yt-dlp para capturar lives')


def render_pending_marks(jid,completed,final=False):
    from . import render_queue_v28 as queue
    queue.schedule(jid,completed,final=final)
    return sum(float(x['dur']) for x in completed)

def render_automatic_candidates(jid,completed,centers,lastclip,final=False):
    from . import render_queue_v28 as queue
    return queue.schedule(jid,completed,centers,lastclip,final=final)


def work(jid):
    from . import capture_v26
    return capture_v26.run_capture(jid,sys.modules[__name__])


def _capture_failure_message(error):
    if error is not None:
        code=getattr(error,'sqlite_errorcode',None)
        if getattr(error,'errno',None) in (errno.ENOSPC,errno.EDQUOT) or (
            isinstance(error,sqlite3.Error) and (code==sqlite3.SQLITE_FULL or
                                               'disk is full' in str(error).lower())
        ):
            return 'Captura interrompida: espaço insuficiente; segmentos salvos preservados'
    return 'Captura interrompida inesperadamente; segmentos salvos preservados'


def _settle_monitor_exit(jid,message):
    """Never overwrite a terminal state or a user-requested later resume."""
    exe(
        'UPDATE jobs SET state=CASE WHEN stop=1 THEN "STOPPED" WHEN pause_requested=1 THEN "PAUSED" ELSE "FAILED" END,'
        'message=CASE WHEN stop=1 THEN "Parado por você" '
        'WHEN pause_requested=1 THEN "Monitoramento pausado; segmentos e ID preservados" ELSE ? END,updated=? '
        'WHERE id=? AND state IN ("CONNECTING","CAPTURING","RECONNECTING","ANALYZING","RENDERING","PAUSING")',
        (message,time.time(),jid),
    )


def worker_loop(pending=None):
    # Retry a terminal-state write after ENOSPC; disk-full errors can affect SQLite too.
    pending={} if pending is None else pending
    while True:
        jid=None
        try:
            with LOCK:
                for exited,message in list(pending.items()):
                    _settle_monitor_exit(exited,message)
                    pending.pop(exited)
                    _MONITOR_BUSY.discard(exited)
                jobs=qry('SELECT id FROM jobs WHERE state="QUEUED" AND stop=0 AND pause_requested=0 ORDER BY created LIMIT ?',
                         (MAX_STREAMS+1,))
                from .vps_storage import active as storage_active
                job=next((row for row in jobs if row['id'] not in _MONITOR_BUSY),None) if not storage_active() else None
                if job and exe('UPDATE jobs SET state="CONNECTING",message=?,updated=? WHERE id=? AND state="QUEUED" AND stop=0 AND pause_requested=0',
                               ('Conectando à transmissão',time.time(),job['id'])):
                    jid=job['id']
                    _MONITOR_BUSY.add(jid)
            if jid is None:
                time.sleep(2)
                continue
            error=None
            try:work(jid)
            except Exception as exc:
                error=exc
                print('Monitor worker:',type(exc).__name__,getattr(exc,'errno',None),file=sys.stderr)
            with LOCK:
                pending[jid]=_capture_failure_message(error)
                _settle_monitor_exit(jid,pending[jid])
                pending.pop(jid)
                _MONITOR_BUSY.discard(jid)
        except (OSError,sqlite3.Error) as exc:
            print('Monitor state persistence:',type(exc).__name__,getattr(exc,'errno',None),file=sys.stderr)
            time.sleep(4)


class Handler(http.server.BaseHTTPRequestHandler):
    server_version='CortaLiveNext/1.0'
    def auth(self):
        bearer=self.headers.get('Authorization','')
        cookie=http.cookies.SimpleCookie()
        try:cookie.load(self.headers.get('Cookie',''))
        except Exception:pass
        val=cookie.get('cortalive_session')
        return hmac.compare_digest(bearer,'Bearer '+KEY) or (val is not None and hmac.compare_digest(val.value,KEY))
    def out(self,status,payload):
        b=json.dumps(payload,ensure_ascii=False).encode()
        self.send_response(status);self.send_header('Content-Type','application/json; charset=utf-8')
        self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
    def body(self):
        n=int(self.headers.get('Content-Length','0'))
        if n<1 or n>8192:raise ValueError('Tamanho inválido')
        obj=json.loads(self.rfile.read(n))
        if not isinstance(obj,dict):raise ValueError('JSON inválido')
        return obj
    def servefile(self,path,mime='text/html; charset=utf-8'):
        if not path.is_file():return self.send_error(404)
        sz=path.stat().st_size
        seek=mime=='video/mp4';begin=0;end=sz-1;status=200
        if seek and self.headers.get('Range'):
            match=re.fullmatch(r'bytes=(\d+)-(\d*)',self.headers['Range'].strip())
            if not match:return self.send_error(416)
            begin=int(match.group(1));end=min(sz-1,int(match.group(2))) if match.group(2) else sz-1
            if begin>=sz or end<begin:return self.send_error(416)
            status=206
        self.send_response(status);self.send_header('Content-Type',mime)
        self.send_header('Cache-Control','no-store, max-age=0')
        self.send_header('Pragma','no-cache');self.send_header('Expires','0')
        if seek:
            self.send_header('Accept-Ranges','bytes')
            if status==206:self.send_header('Content-Range',f'bytes {begin}-{end}/{sz}')
        self.send_header('Content-Length',str(end-begin+1))
        self.send_header('Content-Disposition','inline; filename="'+path.name+'"')
        self.end_headers()
        try:
            with path.open('rb') as f:
                f.seek(begin);remaining=end-begin+1
                while remaining>0:
                    block=f.read(min(256*1024,remaining))
                    if not block:break
                    self.wfile.write(block);remaining-=len(block)
        except (BrokenPipeError,ConnectionResetError):pass

    def library_filter_metadata(self, clips):
        from .clip_library import add_filter_metadata
        publisher_db=None
        if self.client_address[0] in ('127.0.0.1','::1'):
            try:
                from publisher_local.ui_api import HOME,SOURCE
                if DATA.resolve()==SOURCE.resolve():publisher_db=HOME/'queue.sqlite3'
            except (ImportError,OSError):pass
        return add_filter_metadata(clips,qry,DATA,publisher_db)

    def do_GET(self):
        path=urlsplit(self.path).path
        static={'/':'text/html; charset=utf-8','/app.js':'text/javascript; charset=utf-8','/style.css':'text/css; charset=utf-8',
                '/clip-filters.js':'text/javascript; charset=utf-8','/clip-filters.css':'text/css; charset=utf-8'}
        if path in static:
            p=ROOT/'web'/('index.html' if path=='/' else path[1:]);return self.servefile(p,static[path])
        if path=='/health':return self.out(200,{'ok':True,'name':'CortaLive Next','version':'2.8.1','renderer':'stable-corner-crop-v275','hybrid_protocol':1,'hybrid_config':True,'revision':RUNTIME_REVISION})
        if not self.auth():return self.out(401,{'error':'Entre com a chave deste motor'})
        if path=='/api/vps-inbox' or path.startswith('/api/vps-inbox/'):
            from . import vps_inbox_server
            return vps_inbox_server.handle(self,sys.modules[__name__],path)
        if path=='/api/hybrid/render-slot' or path.startswith('/api/hybrid/render/'):
            from . import remote_render
            return remote_render.handle_get(self,sys.modules[__name__],path)
        if path=='/api/streamer-stats':return self.out(200,{'streamers':streamer_stats()})
        if re.fullmatch(r'/api/clips/[a-f0-9]{32}/tools',path):
            try:return self.out(200,clip_tools(path.split('/')[3]))
            except ValueError as e:return self.out(404,{'error':str(e)})
        if re.fullmatch(r'/api/clip-edits/[a-f0-9]{32}/video',path):
            ident=path.split('/')[3]
            row=qry("SELECT e.id FROM clip_edits e JOIN clips c ON c.id=e.parent_id WHERE e.id=? AND e.state='done'",(ident,),True)
            media=DATA/'edits'/(ident+'.mp4')
            if not row or media.is_symlink() or not media.is_file():return self.out(404,{'error':'Versão alternativa indisponível'})
            return self.servefile(media,'video/mp4')
        if path=='/api/diagnostics':
            return self.out(200,system_diagnostics())
        if path=='/api/render-diagnostics':
            from . import render_diagnostics
            try:return self.out(200,render_diagnostics.status(sys.modules[__name__]))
            except (OSError,sqlite3.Error,ValueError,RuntimeError):
                return self.out(503,{'error':'Não consegui consultar os cortes deste motor.'})
        raw_storage=re.fullmatch(r'/api/storage-raw/([a-f0-9]{32})',path)
        if raw_storage:
            from . import vps_storage
            if not vps_storage.raw_session_enabled():return self.out(404,{'error':'Opção indisponível neste motor.'})
            try:return self.out(200,vps_storage.raw_session_preview(sys.modules[__name__],raw_storage.group(1)))
            except ValueError as exc:return self.out(409,{'error':str(exc)})
            except (OSError,sqlite3.Error,KeyError,TypeError):return self.out(503,{'error':'Não consegui confirmar a gravação. Nada foi apagado.'})
        if path=='/api/storage-preview':
            from . import vps_storage
            try:return self.out(200,vps_storage.report(sys.modules[__name__]))
            except (OSError,sqlite3.Error,ValueError,RuntimeError):
                return self.out(503,{'error':'Não consegui verificar o espaço deste motor.'})
        if path=='/api/phone-events':
            try:
                q=parse_qs(urlsplit(self.path).query)
                return self.out(200,phone_events(int(q.get('after',['0'])[0]),float(q.get('since',['0'])[0])))
            except (ValueError,OverflowError,TypeError):return self.out(400,{'error':'Cursor inválido'})
        hybrid_upload_status=re.fullmatch(r'/api/hybrid/candidates/([a-f0-9]{32})/upload',path)
        if hybrid_upload_status:
            try:
                query=parse_qs(urlsplit(self.path).query,strict_parsing=True)
                source_digest=query.get('source_digest',[''])[0]
                revision=int(query.get('revision',['0'])[0])
                from publisher_local.hybrid_remote import HybridRemoteStore
                store=HybridRemoteStore(DATA)
                try:status=store.upload_progress(hybrid_upload_status.group(1),source_digest,revision)
                finally:store.close()
                return self.out(200,status)
            except (ValueError,TypeError,sqlite3.Error):return self.out(400,{'error':'Estado de envio inválido'})
            except OSError:return self.out(503,{'error':'Estado de envio indisponível'})
        hybrid_match=re.fullmatch(r'/api/hybrid/candidates/([a-f0-9]{32})',path)
        if hybrid_match:
            try:
                from publisher_local.hybrid_remote import HybridRemoteStore
                store=HybridRemoteStore(DATA)
                try:item=store.get(hybrid_match.group(1))
                finally:store.close()
                if not item:return self.out(404,{'error':'Candidato híbrido não encontrado'})
                if item['state']=='DELETED':return self.out(410,{'clip_id':item['clip_id'],'state':'DELETED'})
                result={'clip_id':item['clip_id'],'digest':item['source_digest'],'revision':item['revision'],'state':'QUEUED','analysis':None}
                try:
                    from publisher_local.queue_local import Queue
                    q=Queue()
                    try:
                        q.scan()
                        if q.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='gemini_work'").fetchone():
                            row=q.db.execute("SELECT state,result_json,error_code FROM gemini_work WHERE clip_id=? AND digest=? ORDER BY updated DESC LIMIT 1",(item['clip_id'],item['digest'])).fetchone()
                            if row:
                                result['state']=row['state']
                                raw=row['result_json']
                                if not raw:
                                    prior=q.db.execute("SELECT original_json FROM gemini_quality_pass WHERE clip_id=? AND digest=?",(item['clip_id'],item['digest'])).fetchone()
                                    raw=prior[0] if prior else ''
                                if raw:
                                    try:
                                        from .dynamic_layout import validate_context
                                        result['layout_scenes']=validate_context(json.loads(raw).get('layout_scenes'),float((item.get('metadata') or json.loads(item.get('metadata_json','{}')))['duration']))
                                    except (ValueError,TypeError,KeyError,AttributeError):pass
                                if row['state']=='DONE' and row['result_json']:
                                    try:result['analysis']=json.loads(row['result_json'])
                                    except (ValueError,TypeError):result['analysis']=None
                                elif row['state']=='FAILED':result['error_code']=row['error_code']
                    finally:q.db.close()
                except (OSError,sqlite3.Error,ValueError):pass
                return self.out(200,result)
            except (OSError,sqlite3.Error):return self.out(503,{'error':'Estado híbrido indisponível'})
        if path=='/api/hybrid/status':
            if self.client_address[0] not in ('127.0.0.1','::1'):
                return self.out(403,{'error':'Estado híbrido disponível somente no Termux local'})
            from publisher_local.hybrid_client import load_config
            from publisher_local.hybrid_sync import HybridOutbox
            from publisher_local.ui_api import HOME
            config=load_config(HOME)
            outbox=HybridOutbox(HOME/'queue.sqlite3')
            try:sync=outbox.summary()
            finally:outbox.close()
            return self.out(200,{'enabled':config.get('enabled') is True,'media_consent':config.get('media_consent') is True,'sync':sync})
        if path in ('/api/publisher/status','/api/publisher/options','/api/publisher/gemini'):
            return self.publisher_request(path)
        if path=='/api/clip-series':
            from .clip_series import history
            rows = qry('SELECT * FROM clips WHERE sequence_start IS NOT NULL AND sequence_connection IS NOT NULL')
            try:
                from publisher_local.ui_api import accepted_sequence_links
                links=accepted_sequence_links()
            except Exception:links=[]
            series=history(rows,links)
            known=self.library_filter_metadata([clip for story in series for clip in story['clips']])
            return self.out(200, {'series':series,'publication_known':known})
        if path=='/api/clip-library-page':
            from . import clip_pages
            from urllib.parse import parse_qs
            try: result=clip_pages.page(qry,parse_qs(urlsplit(self.path).query,keep_blank_values=True))
            except (ValueError,TypeError):return self.out(400,{'error':'Página inválida'})
            self.library_filter_metadata(result['clips'])
            return self.out(200,result)
        if path=='/api/status':
            from .clip_pages import count as clip_count
            jobs=qry('SELECT * FROM jobs WHERE id NOT LIKE "hybrid%" ORDER BY CASE WHEN state IN ("QUEUED","CONNECTING","CAPTURING","RECONNECTING","ANALYZING","RENDERING","PAUSING") THEN 0 ELSE 1 END, created DESC LIMIT 20');clips=qry("SELECT * FROM clips WHERE coalesce(source_platform, '')<>'hybrid' ORDER BY created DESC,id DESC LIMIT 50")
            layout={x['job_id']:x['camera'] for x in qry('SELECT * FROM layouts')}
            for job in jobs:
                from .dynamic_layout import normalize_preference
                job['camera']=normalize_preference(layout.get(job['id'],'auto'))
                job['min_score']=job_min_score(job['id'])
                job['manual']=not bool(qry('SELECT channel_id FROM channel_streams WHERE job_id=?',(job['id'],),True))
                from .live_blocks import read_summary
                job['live_cycle']=read_summary(DATA/'sessions'/job['id'])
                try:job['last_block_at']=(DATA/'sessions'/job['id']/'capture-timeline.json').stat().st_mtime
                except OSError:job['last_block_at']=None
            marks=qry('SELECT * FROM marks WHERE status IN ("pending","rendering","done","error") ORDER BY created DESC LIMIT 120')
            active_count=len(qry('SELECT id FROM jobs WHERE state IN ("QUEUED","CONNECTING","CAPTURING","RECONNECTING","ANALYZING","RENDERING","PAUSING")'))
            try: channels=channel_monitor().list()
            except Exception: channels=[]
            from .clip_series import history,title_map
            titles=title_map(history(qry('SELECT * FROM clips WHERE sequence_start IS NOT NULL AND sequence_connection IS NOT NULL')))
            for clip in clips:
                if clip['id'] in titles:clip['series_title']=titles[clip['id']]
                stream=qry('SELECT * FROM channel_streams WHERE job_id=? ORDER BY detected_at DESC LIMIT 1',(clip['job_id'],),True)
                parent=qry('SELECT url,platform FROM jobs WHERE id=?',(clip['job_id'],),True)
                source_meta=resolve_clip_source(stream,(parent or {}).get('url',''),(parent or {}).get('platform',''))
                updates={key:source_meta[key] for key in ('source_channel_id','source_name','source_platform','source_stream_id','source_date')
                         if key in clip and not clip.get(key) and source_meta[key]}
                if updates:
                    exe('UPDATE clips SET '+','.join(key+'=?' for key in updates)+' WHERE id=?',tuple(updates.values())+(clip['id'],))
                    clip.update(updates)
                if not clip.get('source_name'): clip['source_name']='Origem não identificada'
            try:
                from publisher_local.ui_api import gallery_titles
                if self.client_address[0] in ('127.0.0.1','::1'):
                    suggestions=gallery_titles(DATA,clips)
                    for clip in clips:
                        if clip['id'] in suggestions:clip['suggested_title']=suggestions[clip['id']]
            except (ImportError, OSError, sqlite3.Error, ValueError):pass
            self.library_filter_metadata(clips)
            hybrid_status={'enabled':False,'media_consent':False,'sync':{'pending_analysis':0,'pending_deletions':0,'failed':0}}
            if self.client_address[0] in ('127.0.0.1','::1'):
                try:
                    from publisher_local.hybrid_client import load_config
                    from publisher_local.hybrid_sync import HybridOutbox
                    from publisher_local.ui_api import HOME
                    cfg=load_config(HOME);outbox=HybridOutbox(HOME/'queue.sqlite3')
                    try:summary=outbox.summary()
                    finally:outbox.close()
                    hybrid_status={'enabled':cfg.get('enabled') is True,'media_consent':cfg.get('media_consent') is True,'sync':summary}
                except (OSError,sqlite3.Error,ValueError):pass
            return self.out(200,{'jobs':jobs,'clips':clips,'marks':marks,'channels':channels,'engine_online':True,'channel_detection':{'provider':'yt-dlp','verified_platforms':[],'status':'experimental','message':'Detecção depende do extrator e não foi validada com credenciais/API real.'},'total_clips':clip_count(qry),'max_streams':MAX_STREAMS,'active_captures':min(MAX_STREAMS,active_count),'render':__import__('core.render_queue_v28',fromlist=['snapshot']).snapshot(),'resource_mode':RESOURCE_MODE.snapshot(),'hybrid':hybrid_status})
        if path=='/api/channels':
            return self.out(200,{'channels':channel_monitor().list(),'engine_online':True,'max_streams':MAX_STREAMS})
        if path=='/api/codespaces/status':
            from . import codespaces_control as cs
            if not self.local_controller_request(cs):
                return self.out(403,{'error':'Controle do Codespaces permitido apenas no Termux local'})
            return self.out(200,cs.state())
        if re.fullmatch(r'/api/clips/[a-f0-9]{32}/video',path):
            cid=path.split('/')[3];c=qry('SELECT * FROM clips WHERE id=? AND coalesce(source_platform,\'\')<>\'hybrid\'',(cid,),True)
            if not c:
                edit=qry("SELECT e.id FROM clip_edits e JOIN clips c ON c.id=e.parent_id WHERE e.id=? AND e.state='done'",(cid,),True)
                path=DATA/'edits'/(cid+'.mp4')
                if edit and path.is_file() and not path.is_symlink():return self.servefile(path,'video/mp4')
                return self.out(404,{'error':'Clipe não encontrado'})
            return self.servefile(DATA/'clips'/c['filename'],'video/mp4')
        return self.out(404,{'error':'Rota não encontrada'})
    def publisher_request(self,path,b=None):
        # Publisher remains optional and exclusively available to the local authenticated Termux engine.
        if self.client_address[0] not in ('127.0.0.1','::1') or not self.auth():
            return self.out(403,{'error':'Publisher disponível somente no motor local'})
        if b is not None:
            origin=self.headers.get('Origin','')
            host=self.headers.get('Host','')
            if self.headers.get('X-CortaLive-Publisher')!='1' or origin not in ('http://'+host,'https://'+host):
                return self.out(403,{'error':'Origem de solicitação inválida'})
        try:
            from publisher_local import ui_api
            if not ui_api.available(DATA):
                return self.out(503,{'error':'Configure o Publisher local primeiro'})
            if path=='/api/publisher/status' and b is None:return self.out(200,ui_api.listing())
            if path=='/api/publisher/options' and b is None:return self.out(200,ui_api.options())
            if path=='/api/publisher/gemini' and b is None:return self.out(200,ui_api.gemini_status())
            if path=='/api/publisher/gemini/settings' and b is not None:return self.out(200,ui_api.gemini_settings(b))
            if path=='/api/publisher/gemini/test' and b is not None:return self.out(200,ui_api.gemini_test())
            match=re.fullmatch(r'/api/publisher/([a-f0-9]{32})/gemini/retry',path)
            if match and b is not None:return self.out(202,ui_api.retry_gemini(match.group(1)))
            if path=='/api/publisher/pause' and b is not None:return self.out(200,ui_api.set_pause(b.get('paused')))
            match=re.fullmatch(r'/api/publisher/([a-f0-9]{32})/enqueue',path)
            if match and b is not None:return self.out(201,ui_api.enqueue(match.group(1),b))
            match=re.fullmatch(r'/api/publisher/([a-f0-9]{32})/sequence',path)
            if match and b is not None:return self.out(200,ui_api.accept_sequence(match.group(1),b))
        except ValueError as e:return self.out(400,{'error':str(e)[:160]})
        except Exception:return self.out(503,{'error':'Publisher indisponível ou ocupado; tente novamente'})
        return self.out(404,{'error':'Rota não encontrada'})
    def local_controller_request(self,cs):
        return cs.enabled() and self.client_address[0] in ('127.0.0.1','::1') and self.auth()
    def do_POST(self):
        path=urlsplit(self.path).path
        if re.fullmatch(r'/api/vps-inbox/[a-f0-9]{32}/received',path):
            from . import vps_inbox_server
            return vps_inbox_server.handle_delivery_receipt(self,sys.modules[__name__],path)
        if re.fullmatch(r'/api/vps-inbox/[a-f0-9]{32}/delete',path):
            from . import vps_inbox_server
            return vps_inbox_server.handle_delete(self,sys.modules[__name__],path)
        if path.startswith('/api/hybrid/render/'):
            from . import remote_render
            return remote_render.handle_post(self,sys.modules[__name__],path)
        if path=='/api/hybrid/performance':
            if not self.auth():return self.out(401,{'error':'Não autenticado'})
            if self.headers.get('X-CortaLive-Hybrid-Protocol')!='1':return self.out(400,{'error':'Protocolo inválido'})
            try:
                length=int(self.headers.get('Content-Length','0'))
                if not 0<length<=256000:return self.out(413,{'error':'Lote inválido'})
                data=json.loads(self.rfile.read(length))
                from publisher_local.performance import receive
                home=Path(os.environ.get('CORTALIVE_PUBLISHER_HOME',str(Path.home()/'.cortalive-publisher-local')))
                with sqlite3.connect(home/'queue.sqlite3',timeout=5) as db:
                    count=receive(db,data['rows'])
                return self.out(200,{'accepted':count})
            except (ValueError,TypeError,KeyError):return self.out(400,{'error':'Métricas inválidas'})
            except (OSError,sqlite3.Error):return self.out(503,{'error':'Histórico indisponível'})
        hybrid_upload=re.fullmatch(r'/api/hybrid/candidates/([a-f0-9]{32})',path)
        hybrid_delete=re.fullmatch(r'/api/hybrid/candidates/([a-f0-9]{32})/delete',path)
        hybrid_part=re.fullmatch(r'/api/hybrid/candidates/([a-f0-9]{32})/parts/(\d+)',path)
        hybrid_complete=re.fullmatch(r'/api/hybrid/candidates/([a-f0-9]{32})/complete',path)
        hybrid_retry=re.fullmatch(r'/api/hybrid/candidates/([a-f0-9]{32})/retry',path)
        if hybrid_upload or hybrid_delete or hybrid_part or hybrid_complete or hybrid_retry:
            if not self.auth():return self.out(401,{'error':'Não autenticado'})
            if self.headers.get('X-CortaLive-Hybrid-Protocol')!='1':
                return self.out(400,{'error':'Versão do protocolo híbrido incompatível'})
            if hybrid_delete:
                from publisher_local.hybrid_remote import HybridRemoteStore
                from . import remote_render
                ident=hybrid_delete.group(1)
                with LOCK:
                    store=HybridRemoteStore(DATA)
                    try:
                        source_clip=qry('SELECT filename,source_platform FROM clips WHERE id=?',(ident,),True)
                        if source_clip and (source_clip.get('source_platform')!='hybrid' or not source_clip['filename'].startswith('hybrid-'+ident+'-')):
                            return self.out(409,{'error':'ID pertence a um clipe independente'})
                        store.tombstone(ident)
                        candidate=store.get(ident) or {}
                        if candidate.get('media_path') and (Path(candidate['media_path']).exists() or Path(candidate['media_path']).is_symlink()):
                            return self.out(503,{'error':'Proxy remoto ainda existe'})
                        # A previous attempt may have marked the proxy deleted
                        # before its local copy could be removed. Retry cleanup.
                        if not remote_render.remove_deleted_result(sys.modules[__name__],ident):
                            return self.out(503,{'error':'Exclusão remota ainda em andamento'})
                        from publisher_local import ui_api
                        result=ui_api.delete_local(ident,propagate=False)
                        if not result.get('ok') or result.get('managed_gallery_copy_removed') is False:
                            return self.out(503,{'error':'Exclusão híbrida pendente'})
                        cleanup_clip_edits()
                        if qry('SELECT id FROM clips WHERE id=?',(ident,),True):
                            return self.out(503,{'error':'Arquivo remoto ainda registrado'})
                        return self.out(200,{'ok':True,'clip_id':ident,'state':'DELETED','local':True})
                    except ValueError as e:return self.out(409,{'error':str(e)[:160]})
                    except Exception:return self.out(503,{'error':'Exclusão híbrida pendente; a operação será retentada'})
                    finally:store.close()
            if hybrid_retry:
                if self.headers.get('X-CortaLive-Media-Consent')!='yes':return self.out(403,{'error':'Consentimento explícito de mídia ausente'})
                size=int(self.headers.get('Content-Length','0'))
                if size!=2 or self.rfile.read(size)!=b'{}':return self.out(400,{'error':'Retry inválido'})
                source_digest=self.headers.get('X-CortaLive-Source-Digest','')
                revision=int(self.headers.get('X-CortaLive-Revision','0'))
                from publisher_local.hybrid_remote import HybridRemoteStore
                store=HybridRemoteStore(DATA)
                try:
                    result=store.retry_analysis(hybrid_retry.group(1),source_digest,revision)
                    if result is None:return self.out(404,{'error':'Candidato híbrido não encontrado'})
                    return self.out(200,result)
                except ValueError as e:return self.out(409,{'error':str(e)[:160]})
                except (OSError,sqlite3.Error):return self.out(503,{'error':'Retry Gemini indisponível'})
                finally:store.close()
            if hybrid_part or hybrid_complete:
                if self.headers.get('X-CortaLive-Media-Consent')!='yes':
                    return self.out(403,{'error':'Consentimento explícito de mídia ausente'})
                if not HYBRID_UPLOAD_SLOTS.acquire(blocking=False):
                    return self.out(503,{'error':'Recepção híbrida ocupada; tente novamente'})
                store=None
                try:
                    from publisher_local.hybrid_remote import HybridRemoteStore,register_source_clip
                    ident=(hybrid_part or hybrid_complete).group(1)
                    source_digest=self.headers.get('X-CortaLive-Source-Digest','')
                    revision=int(self.headers.get('X-CortaLive-Revision','0'))
                    total_size=int(self.headers.get('X-CortaLive-Total-Size','0'))
                    store=HybridRemoteStore(DATA)
                    if hybrid_part:
                        size=int(self.headers.get('Content-Length','0'))
                        if size<1 or size>HybridRemoteStore.PART_BYTES:
                            raise ValueError('Parte fora do limite')
                        if self.headers.get('Content-Type','').split(';',1)[0].strip().lower()!='application/octet-stream':
                            raise ValueError('Formato de parte inválido')
                        index=int(self.headers.get('X-CortaLive-Part-Index','-1'))
                        count=int(self.headers.get('X-CortaLive-Part-Count','0'))
                        part_digest=self.headers.get('X-CortaLive-Part-SHA256','')
                        store.accept_part(ident,source_digest,revision,index,count,total_size,part_digest,self.rfile,size)
                        return self.out(202,{'clip_id':ident,'revision':revision,'part':index,'state':'RECEIVED'})
                    size=int(self.headers.get('Content-Length','0'))
                    if size!=2 or self.rfile.read(size)!=b'{}':raise ValueError('Finalização inválida')
                    count=int(self.headers.get('X-CortaLive-Part-Count','0'))
                    digest_header=self.headers.get('X-CortaLive-Digest','')
                    import base64
                    raw=self.headers.get('X-CortaLive-Metadata','')
                    if len(raw)>6000:raise ValueError('Metadados fora do limite')
                    metadata=json.loads(base64.urlsafe_b64decode(raw+'='*((-len(raw))%4)).decode('utf-8'))
                    if metadata.get('source_digest')!=source_digest:raise ValueError('Hash de origem inválido')
                    item=store.finalize_parts(ident,source_digest,revision,count,total_size,digest_header,metadata)
                    if not item:return self.out(410,{'error':'Clipe excluído; tombstone persistente'})
                    source=register_source_clip(DATA,ident,item)
                    return self.out(202,{'clip_id':source['clip_id'],'digest':source_digest,'revision':revision,'state':'QUEUED'})
                except (ValueError,TypeError,UnicodeError,json.JSONDecodeError) as e:
                    return self.out(400,{'error':str(e)[:180]})
                except BlockingIOError:
                    return self.out(503,{'error':'Orçamento de armazenamento híbrido ocupado'})
                except OSError as e:
                    if 'reserva' in str(e).lower():return self.out(507,{'error':'Espaço livre abaixo da reserva híbrida'})
                    return self.out(503,{'error':'Não foi possível persistir a parte híbrida'})
                except sqlite3.Error:return self.out(503,{'error':'Não foi possível atualizar a fila híbrida'})
                finally:
                    if store is not None:store.close()
                    HYBRID_UPLOAD_SLOTS.release()
            if self.headers.get('X-CortaLive-Media-Consent')!='yes':
                return self.out(403,{'error':'Consentimento explícito de mídia ausente'})
            try:
                size=int(self.headers.get('Content-Length','0'))
                if size<1 or size>32*1024*1024:raise ValueError('Proxy fora do limite')
                if self.headers.get('Content-Type','').split(';',1)[0].strip().lower()!='video/mp4':
                    raise ValueError('Formato de proxy inválido')
                from core.disk_guard import minimum_free_gb_from_environment,minimum_free_space_available
                reserve=minimum_free_gb_from_environment(os.environ.get('CORTALIVE_MIN_FREE_GB','5'))
                if not minimum_free_space_available(DATA,reserve):
                    return self.out(507,{'error':'Espaço livre abaixo da reserva do VPS; proxy não recebido'})
                digest_header=self.headers.get('X-CortaLive-Digest','')
                source_digest=self.headers.get('X-CortaLive-Source-Digest','')
                revision=int(self.headers.get('X-CortaLive-Revision','0'))
                import base64
                raw=self.headers.get('X-CortaLive-Metadata','')
                if len(raw)>6000:raise ValueError('Metadados fora do limite')
                metadata=json.loads(base64.urlsafe_b64decode(raw+'='*((-len(raw))%4)).decode('utf-8'))
                if not re.fullmatch(r'[a-f0-9]{64}',source_digest) or metadata.get('source_digest')!=source_digest:
                    raise ValueError('Hash da mídia de origem inválido')
                from publisher_local.hybrid_remote import HybridRemoteStore,register_source_clip
                if not HYBRID_UPLOAD_SLOTS.acquire(blocking=False):
                    return self.out(503,{'error':'Recepção híbrida ocupada; tente novamente'})
                store=None
                try:
                    store=HybridRemoteStore(DATA)
                    item=store.accept_stream(hybrid_upload.group(1),self.rfile,size,digest_header,revision,metadata)
                    if not item:return self.out(410,{'error':'Clipe excluído; tombstone persistente'})
                    source=register_source_clip(DATA,hybrid_upload.group(1),item)
                    return self.out(202,{'clip_id':source['clip_id'],'digest':source_digest,'revision':revision,'state':'QUEUED'})
                finally:
                    if store is not None:store.close()
                    HYBRID_UPLOAD_SLOTS.release()
            except (ValueError,TypeError,UnicodeError,json.JSONDecodeError) as e:
                return self.out(400,{'error':str(e)[:180]})
            except (OSError,sqlite3.Error,BlockingIOError):
                return self.out(503,{'error':'Não foi possível persistir o proxy'})
        try:b=self.body()
        except Exception:return self.out(400,{'error':'JSON inválido'})
        if path=='/api/login':
            if not hmac.compare_digest(str(b.get('key','')),KEY):return self.out(401,{'error':'Chave incorreta'})
            payload=b'{"ok":true}'
            self.send_response(200);self.send_header('Content-Type','application/json')
            secure='; Secure' if self.headers.get('X-Forwarded-Proto','').lower()=='https' else ''
            self.send_header('Set-Cookie','cortalive_session='+KEY+'; HttpOnly; SameSite=Strict; Path=/'+secure)
            self.send_header('Content-Length',str(len(payload)));self.end_headers();return self.wfile.write(payload)
        if not self.auth():return self.out(401,{'error':'Não autenticado'})
        from . import vps_storage
        raw_storage=re.fullmatch(r'/api/storage-raw/([a-f0-9]{32})',path)
        if raw_storage:
            if not vps_storage.raw_session_enabled():return self.out(404,{'error':'Opção indisponível neste motor.'})
            if self.headers.get_content_type()!='application/json' or not isinstance(b,dict) or set(b)!={'confirm','revision'} or b['confirm'] is not True:
                return self.out(400,{'error':'Confirme a gravação e o espaço indicado na prévia.'})
            try:return self.out(200,vps_storage.delete_raw_session(sys.modules[__name__],raw_storage.group(1),b['revision']))
            except ValueError as exc:return self.out(409,{'error':str(exc)})
            except (OSError,sqlite3.Error,KeyError,TypeError):return self.out(503,{'error':'Não consegui confirmar a gravação. Atualize a prévia.'})
        if path=='/api/storage-cleanup':
            if not isinstance(b,dict) or b.get('confirm') is not True:
                return self.out(400,{'error':'Confirme a limpeza da VPS.'})
            try:return self.out(200,vps_storage.cleanup(sys.modules[__name__]))
            except ValueError as exc:return self.out(409,{'error':str(exc)})
            except (OSError,sqlite3.Error):return self.out(503,{'error':'Não consegui confirmar o resultado da limpeza.'})
        if vps_storage.active() and (path in ('/api/jobs','/api/channels') or path.startswith(('/api/jobs/','/api/channels/','/api/clips/','/api/marks/'))):
            return self.out(409,{'error':'Aguarde terminar a limpeza da VPS.'})
        if worker_only() and (path in ('/api/jobs','/api/channels') or re.fullmatch(r'/api/channels/[a-f0-9]{32}/resume',path) or re.fullmatch(r'/api/jobs/[a-f0-9]{32}/(restart|resume|mark)',path) or re.fullmatch(r'/api/clips/[a-f0-9]{32}/edit',path)):
            return self.out(409,{'error':'VPS dedicada ao Gemini e à renderização do Termux'})
        if path=='/api/render-diagnostics/retry':
            if worker_only():return self.out(409,{'error':'Use o motor do Redmi para tentar o corte novamente.'})
            if not isinstance(b,dict) or set(b)!={'kind','id'}:
                return self.out(400,{'error':'Selecione uma tarefa válida para tentar novamente.'})
            from . import render_diagnostics
            try:return self.out(202,render_diagnostics.retry(sys.modules[__name__],b['kind'],b['id']))
            except (ValueError,RuntimeError) as ex:return self.out(409,{'error':str(ex)})
            except (OSError,sqlite3.Error):return self.out(503,{'error':'O motor não conseguiu confirmar a nova tentativa.'})
        if path=='/api/resource-mode':
            try:return self.out(200,{'resource_mode':RESOURCE_MODE.configure(b.get('enabled'),b.get('safe_optimization',False))})
            except ValueError as e:return self.out(400,{'error':str(e)})
        if path=='/api/hybrid/retry-analysis':
            if self.client_address[0] not in ('127.0.0.1','::1'):
                return self.out(403,{'error':'Retry híbrido disponível somente no Termux local'})
            ident=b.get('clip_id','')
            from publisher_local.queue_local import Queue
            from publisher_local.hybrid_client import load_config
            from publisher_local.hybrid_sync import HybridOutbox
            from publisher_local.hybrid_sync_worker import retry_failed_analysis
            from publisher_local.ui_api import HOME
            config=load_config(HOME)
            if config.get('enabled') is not True or config.get('media_consent') is not True:
                return self.out(409,{'error':'Habilite o modo híbrido e confirme o consentimento de mídia antes do retry'})
            q=Queue(HOME,DATA);outbox=HybridOutbox(HOME/'queue.sqlite3')
            try:count=retry_failed_analysis(q,outbox,ident)
            finally:outbox.close();q.db.close()
            return self.out(200,{'retried':count,'clip_id':ident if count else ''})
        if path=='/api/hybrid/retry-deletions':
            if self.client_address[0] not in ('127.0.0.1','::1'):
                return self.out(403,{'error':'Sincronização híbrida disponível somente no Termux local'})
            from publisher_local.hybrid_sync import HybridOutbox
            from publisher_local.ui_api import HOME
            outbox=HybridOutbox(HOME/'queue.sqlite3')
            try:count=outbox.retry_failed_deletions()
            finally:outbox.close()
            return self.out(200,{'retried':count})
        if path=='/api/hybrid/config':
            if self.client_address[0] not in ('127.0.0.1','::1'):
                return self.out(403,{'error':'Configuração híbrida disponível somente no Termux local'})
            from publisher_local.hybrid_client import save_config
            from publisher_local.ui_api import HOME
            try:
                result=save_config(HOME,b.get('endpoint'),b.get('token'),b.get('enabled'),b.get('media_consent'))
                return self.out(200,result)
            except ValueError as e:return self.out(400,{'error':str(e)[:180]})
        if path.startswith('/api/publisher/'):return self.publisher_request(path,b)
        if path=='/api/channels':
            try:
                return self.out(201,channel_monitor().add(b.get('url'),b.get('name'),b.get('poll_interval',180),validate_min_score(b.get('min_score',MIN_AUTO_SCORE))))
            except (ValueError,RuntimeError) as e:return self.out(400,{'error':str(e)[:240]})
        match=re.fullmatch(r'/api/channels/([a-f0-9]{32})/(pause|resume|stop|remove|rename|edit)',path)
        if match:
            cid,action=match.groups();mon=channel_monitor()
            try:
                if action=='pause': result=mon.pause(cid)
                elif action=='resume': result=mon.resume(cid)
                elif action=='stop': result=mon.stop_current(cid)
                elif action=='remove': result=mon.remove(cid,b.get('confirm') is True)
                elif action=='rename': result=mon.rename(cid,b.get('name'))
                else: result=mon.edit(cid,b.get('url'))
                return self.out(200,result)
            except (ValueError,RuntimeError) as e:return self.out(409,{'error':str(e)[:240]})
        if path in ('/api/codespaces/activate','/api/codespaces/stop'):
            from . import codespaces_control as cs
            if not self.local_controller_request(cs):
                return self.out(403,{'error':'Ação permitida somente no Termux local'})
            try:
                if path.endswith('/stop'):
                    if b.get('confirm') is not True:return self.out(400,{'error':'Confirmação necessária'})
                    return self.out(200,cs.stop())
                if b.get('confirm') is not True:
                    return self.out(400,{'error':'Você precisa confirmar o uso de Codespaces'})
                return self.out(202,cs.activate(create=b.get('create') is True))
            except Exception as ex:return self.out(409,{'error':str(ex)[:220]})
        match=re.fullmatch(r'/api/(jobs|channels)/([a-f0-9]{32})/min-score',path)
        if match:
            try:return self.out(200,set_min_score(*match.groups(),b.get('min_score')))
            except ValueError as e:return self.out(400,{'error':str(e)})
        if path=='/api/jobs':
            try:return self.out(201,create(b.get('url'),b.get('min_score')))
            except ValueError as e:return self.out(400,{'error':str(e)})
        if re.fullmatch(r'/api/jobs/[a-f0-9]{32}/camera',path):
            try:return self.out(200,set_camera(path.split('/')[3],b.get('camera')))
            except ValueError as e:return self.out(409,{'error':str(e)})
        if re.fullmatch(r'/api/jobs/[a-f0-9]{32}/mark',path):
            try:return self.out(201,mark_moment(path.split('/')[3],b.get('note','')))
            except ValueError as e:return self.out(409,{'error':str(e)})
        if re.fullmatch(r'/api/jobs/[a-f0-9]{32}/delete',path):
            try:return self.out(200,delete_job(path.split('/')[3]))
            except ValueError as e:return self.out(409,{'error':str(e)})
        if re.fullmatch(r'/api/jobs/[a-f0-9]{32}/restart',path):
            try:return self.out(200,restart_stopped_job(path.split('/')[3]))
            except ValueError as e:return self.out(409,{'error':str(e)})
        if re.fullmatch(r'/api/jobs/[a-f0-9]{32}/(pause|resume)',path):
            jid,action=path.rsplit('/',1)[0].split('/')[-1],path.rsplit('/',1)[1]
            try:return self.out(200,pause_manual_job(jid) if action=='pause' else resume_manual_job(jid))
            except ValueError as e:return self.out(409,{'error':str(e)})
        if re.fullmatch(r'/api/jobs/[a-f0-9]{32}/stop',path):
            jid=path.split('/')[3];
            stream=qry('SELECT channel_id FROM channel_streams WHERE job_id=?',(jid,),True)
            if stream: channel_monitor().stop_current(stream['channel_id'])
            else:
                exe('UPDATE jobs SET stop=1,state=CASE WHEN state IN ("QUEUED","PAUSED") THEN "STOPPED" ELSE state END,'
                    'message=CASE WHEN state IN ("QUEUED","PAUSED") THEN "Parado por você" ELSE message END,'
                    'pause_requested=0,updated=? WHERE id=?',(time.time(),jid))
            return self.out(200,{'ok':True})
        if re.fullmatch(r'/api/marks/[a-f0-9]{32}/cancel',path):
            from . import render_queue_v28 as queue
            result=queue.cancel_manual(path.split('/')[3])
            if not result.get('cancelled'):
                return self.out(409,{'error':result.get('reason','Esta edição não está mais cancelável')})
            return self.out(202 if result.get('state')=='cancelling' else 200,result)
        if re.fullmatch(r'/api/clip-edits/[a-f0-9]{32}/delete',path):
            ident=path.split('/')[3]
            with LOCK:
                edit=qry("SELECT id FROM clip_edits WHERE id=? AND state IN ('done','error')",(ident,),True)
                if not edit:return self.out(409,{'error':'Edição indisponível ou em andamento'})
                p=DATA/'edits'/(ident+'.mp4')
                if p.is_symlink():return self.out(409,{'error':'Arquivo inválido'})
                p.unlink(missing_ok=True)
                exe('DELETE FROM clip_edits WHERE id=?',(ident,))
            return self.out(200,{'ok':True})
        if re.fullmatch(r'/api/clips/[a-f0-9]{32}/feedback',path):
            try:return self.out(200,save_clip_feedback(path.split('/')[3],b.get('moment'),b.get('layout','')))
            except ValueError as e:return self.out(400,{'error':str(e)})
        if re.fullmatch(r'/api/clips/[a-f0-9]{32}/edit',path):
            try:return self.out(202,{'id':request_clip_edit(path.split('/')[3],b.get('mode'))})
            except ValueError as e:return self.out(409,{'error':str(e)})
        if re.fullmatch(r'/api/clips/[a-f0-9]{32}/rename',path):
            cid=path.split('/')[3]
            title=b.get('title','')
            if not isinstance(title,str) or not 3<=len(title.strip())<=90:
                return self.out(400,{'error':'Título deve ter entre 3 e 90 caracteres'})
            if not qry('SELECT id FROM clips WHERE id=?',(cid,),True):
                return self.out(404,{'error':'Clipe não encontrado'})
            exe('UPDATE clips SET title=? WHERE id=?',(title.strip(),cid))
            return self.out(200,{'ok':True,'title':title.strip()})
        if re.fullmatch(r'/api/clips/[a-f0-9]{32}/delete',path):
            cid=path.split('/')[3]
            try:
                from publisher_local import ui_api
            except ImportError:ui_api=None
            if ui_api is not None and DATA.resolve()==ui_api.SOURCE.resolve() and (ui_api.HOME/'queue.sqlite3').is_file():
                if self.client_address[0] not in ('127.0.0.1','::1'):
                    return self.out(403,{'error':'Exclusão sincronizada somente no motor local'})
                try:
                    with LOCK:
                        result=ui_api.delete_local(cid)
                        cleanup_clip_edits()
                    return self.out(200,result)
                except ValueError as e:return self.out(409,{'error':str(e)})
                except Exception:return self.out(503,{'error':'Não foi possível concluir a exclusão. Tente novamente.'})
            c=qry('SELECT * FROM clips WHERE id=?',(cid,),True)
            gallery_removed=None
            try:
                from publisher_local.export_registry import ensure_schema,mark_deleted,remove_export
                src=sqlite3.connect(DB,timeout=8);ensure_schema(src)
                with src:
                    mark_deleted(src,cid)
                    gallery=Path(os.environ.get('CORTALIVE_EXPORT_DIR',str(Path.home()/'storage'/'movies'/'CortaLive')))
                    gallery_removed=remove_export(src,cid,gallery)
                src.close()
            except (OSError,sqlite3.Error):
                return self.out(503,{'error':'Não foi possível registrar a exclusão definitiva.'})
            if c:
                name=c['filename']
                if Path(name).name!=name or not name.lower().endswith('.mp4'):
                    return self.out(409,{'error':'Nome do clipe inválido.'})
                media=DATA/'clips'/name
                if media.is_symlink():return self.out(409,{'error':'Arquivo simbólico não permitido.'})
                media.unlink(missing_ok=True)
                exe('DELETE FROM clips WHERE id=?',(cid,))
            return self.out(200,{'ok':True,'managed_gallery_copy_removed':gallery_removed})
        return self.out(404,{'error':'Rota não encontrada'})
    def log_message(self,fmt,*args):print('HTTP',self.address_string(),fmt%args)


def configure_service_logging():
    import logging
    from logging.handlers import RotatingFileHandler
    try:max_bytes=max(1048576,min(104857600,int(os.environ.get('CORTALIVE_LOG_MAX_BYTES','5242880'))))
    except (TypeError,ValueError):max_bytes=5242880
    try:keep=max(1,min(10,int(os.environ.get('CORTALIVE_LOG_KEEP','3'))))
    except (TypeError,ValueError):keep=3
    logger=logging.getLogger('cortalive.service');logger.setLevel(logging.INFO);logger.propagate=False
    original_stderr=sys.stderr
    class SafeRotatingFileHandler(RotatingFileHandler):
        # Logging failure must not recurse through redirected stderr or kill a worker.
        last_failure=None
        def handleError(self,record):
            now=time.monotonic()
            if self.last_failure is not None and now-self.last_failure<60:
                return
            self.last_failure=now
            try:
                original_stderr.write('[CortaLive] Falha ao gravar o log; serviço continua.\n')
                original_stderr.flush()
            except Exception:
                pass
    handler=SafeRotatingFileHandler(DATA/'engine.log',maxBytes=max_bytes,backupCount=keep,encoding='utf-8')
    handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
    logger.addHandler(handler)
    class LogStream:
        def __init__(self,level):self.level=level
        def write(self,value):
            for line in str(value).splitlines():
                if line.strip():logger.log(self.level,line)
            return len(value)
        def flush(self):
            for item in logger.handlers:
                try:item.flush()
                except OSError:pass
        def isatty(self):return False
    sys.stdout=LogStream(logging.INFO);sys.stderr=LogStream(logging.ERROR)


def recover_jobs_after_boot():
    """Keep explicitly paused monitorings paused across engine restarts."""
    exe('UPDATE jobs SET state="STOPPED",message="Parado antes de reiniciar" WHERE stop=1 AND state IN ("QUEUED","CONNECTING","CAPTURING","RECONNECTING","ANALYZING","RENDERING","PAUSING")')
    exe('UPDATE jobs SET state="PAUSED",message="Pausa preservada após reinício" WHERE stop=0 AND pause_requested=1 AND state IN ("QUEUED","CONNECTING","CAPTURING","RECONNECTING","ANALYZING","RENDERING","PAUSING")')
    exe('UPDATE jobs SET state="QUEUED",message="Retomando captura após reinício" WHERE stop=0 AND pause_requested=0 AND state IN ("CONNECTING","CAPTURING","RECONNECTING","ANALYZING","RENDERING")')


def main():
    a=argparse.ArgumentParser();a.add_argument('--host',default='0.0.0.0');a.add_argument('--port',type=int,default=8766);a.add_argument('--self-test',action='store_true');a.add_argument('--sample',help='Render a local authorized file for end-to-end test');o=a.parse_args()
    if o.sample:
        p=Path(o.sample)
        if not p.is_file():raise SystemExit('Arquivo não encontrado')
        j=uuid.uuid4().hex
        now=time.time()
        exe('INSERT INTO jobs (id,url,platform,state,message,created,updated,segments,seconds,stop) VALUES (?,?,?,?,?,?,?,?,?,?)',(j,p.as_uri(),'local','ANALYZING','Teste com vídeo local',now,now,1,check_media(p),0))
        c=render_clip(j,[p],65,offset=0,seconds=min(50,check_media(p)));logjob(j,'DONE','Teste concluído')
        print(json.dumps({'job':j,'clip':c,'path':str(DATA/'clips'/(c+'.mp4'))},ensure_ascii=False));return
    configure_service_logging()
    # Recover interrupted live sessions after Termux:Boot or an engine restart.
    if worker_only():
        # Dedicated VPS: no local capture, historical queue recovery or independent rendering.
        # Existing archives are retained for verified migration; remote requests use an
        # isolated child process and do not invoke this main() function.
        exe("UPDATE channels SET enabled=0,state='PAUSED' WHERE enabled<>0")
        exe("UPDATE jobs SET state='STOPPED',stop=1,message='VPS dedicada ao processamento remoto' WHERE platform<>'hybrid' AND state IN ('QUEUED','CONNECTING','CAPTURING','RECONNECTING','ANALYZING','RENDERING','PAUSING')")
        print('CORTALIVE-WORKER-ONLY',flush=True)
        server=http.server.ThreadingHTTPServer((o.host,o.port),Handler)
        try:server.serve_forever()
        except KeyboardInterrupt:pass
        finally:server.server_close()
        return
    from . import vps_storage
    vps_storage.resume(sys.modules[__name__],boot=True)
    recover_jobs_after_boot()
    from . import render_queue_v28 as queue
    queue.start(sys.modules[__name__])
    def restore_marks():
        for job in qry('SELECT DISTINCT job_id FROM marks WHERE status IN ("pending","rendering","error")'):
            try:
                exe('UPDATE marks SET status="pending" WHERE job_id=? AND status="rendering"',(job['job_id'],))
                print('RESTORE_MARKS',job['job_id'],queue.recover(job['job_id'],include_errors=True),flush=True)
            except Exception as err:print('RESTORE_ERROR',str(err)[:130],flush=True)
    threading.Thread(target=restore_marks,daemon=True,name='recover-marks').start()
    # Only restore explicitly persisted render tasks. Do not rescan finished
    # broadcasts for new automatic moments at every engine restart.
    for i in range(MAX_STREAMS):
        threading.Thread(target=worker_loop,daemon=True,name=f'cortalive-monitor-{i+1}').start()
    threading.Thread(target=channel_monitor_loop,daemon=True,name='cortalive-channel-supervisor').start()
    print('CORTALIVE-READY',o.host,o.port,flush=True)
    print('PAREAMENTO: chave armazenada no arquivo protegido token.txt',flush=True)
    server=http.server.ThreadingHTTPServer((o.host,o.port),Handler)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()
if __name__=='__main__':main()
