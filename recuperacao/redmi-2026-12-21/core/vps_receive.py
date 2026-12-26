"""Isolated proof of durable import; unreviewed rows do not enter publisher."""
import contextlib, hashlib, json, math, os, re, sqlite3, stat, subprocess, threading, time
from pathlib import Path

_delivery_lock=threading.Lock()
_delivery=None

def _set_delivery(root,ticket,ident,state,received=0,total=0):
    """One receiver worker per process. Hold only ephemeral, non-sensitive metadata."""
    global _delivery
    root=Path(root).resolve()
    data={'clip_id':ident,'state':state}
    if state=='receiving':
        data.update(received_bytes=received,expected_bytes=total)
    with _delivery_lock:
        if state=='start':
            data['state']='starting'
            _delivery=(root,ticket,time.monotonic(),data)
        elif _delivery is not None and _delivery[0]==root and _delivery[1] is ticket:
            _delivery=None if state=='clear' else (root,ticket,time.monotonic(),data)

def delivery_snapshot(root):
    if root is None:return {}
    root=Path(root).resolve()
    with _delivery_lock:cur=_delivery
    if cur is None or cur[0]!=root:return {}
    age=time.monotonic()-cur[2]; data=cur[3]
    if data['state']=='retrying':return dict(data) if age<=120 else {}
    if age>75:return {}
    if age>25:return {'clip_id':data['clip_id'],'state':'paused'}
    return dict(data)

def local_receipt(root,ident):
    """Check persisted download receipt and visible exact MP4, not a UI page."""
    if root is None or not isinstance(ident,str) or not re.fullmatch('[a-f0-9]{32}',ident):
        return False
    root=Path(root).resolve()
    try:
        with contextlib.closing(sqlite3.connect((root/'next.sqlite3').as_uri()+'?mode=ro',uri=True,timeout=.2)) as d:
            row=d.execute("""SELECT c.filename,r.size,r.sha256 FROM clips c
             JOIN vps_delivery_receipts r ON r.id=c.id
             WHERE c.id=? AND c.delivery_origin='vps'""",(ident,)).fetchone()
        if (not row or row[0]!=ident+'.mp4' or type(row[1]) is not int or row[1]<=0
            or not re.fullmatch('[a-f0-9]{64}',str(row[2]))):return False
        file=(root/'clips'/row[0]).lstat()
        return stat.S_ISREG(file.st_mode) and file.st_size==row[1]
    except (OSError,sqlite3.Error,ValueError):
        return False

def fsync_dir(path):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)

def manifest_score(manifest):
    value=manifest.get('score')
    if (manifest.get('source_platform') in ('kick','twitch','youtube','tiktok')
            and type(value) in (int,float) and math.isfinite(value) and 0<value<=100):
        return float(value)
    return 0.


def backfill_scores(root,fetch_manifest,*,limit=250,dry_run=True):
    """Fill only explicitly unscored, verified existing copies; never fetch video."""
    from urllib.error import HTTPError
    root=Path(root).resolve()
    db=root/'next.sqlite3'
    stats={'checked':0,'verified':0,'updated':0}
    if not db.is_file() or type(limit) is not int or not 1<=limit<=1000:
        raise ValueError('invalid backfill scope')
    with contextlib.closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True,timeout=2)) as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='vps_delivery_receipts'").fetchone():
            return stats
        rows=conn.execute("""SELECT c.id,c.filename,c.source_platform,r.sha256,r.size FROM clips c
            JOIN vps_delivery_receipts r ON r.id=c.id WHERE c.delivery_origin='vps'
            AND c.score=0 AND c.source_platform IN ('kick','twitch','youtube','tiktok')
            ORDER BY c.created DESC LIMIT ?""",(limit,)).fetchall()
    for ident,filename,platform,sha,size in rows:
        stats['checked']+=1
        if (not re.fullmatch('[a-f0-9]{32}',ident) or filename!=ident+'.mp4'
                or not re.fullmatch('[a-f0-9]{64}',sha) or type(size) is not int
                or not 0<size<=384*1024*1024):
            continue
        try: m=fetch_manifest('/api/vps-inbox/'+ident+'/manifest')
        except HTTPError as exc:
            if exc.code not in (404,409):raise
            exc.close()
            continue
        if (not isinstance(m,dict) or m.get('id')!=ident or m.get('filename')!=filename
                or m.get('source_platform')!=platform or m.get('sha256')!=sha
                or type(m.get('size')) is not int or m['size']!=size):
            continue
        score=manifest_score(m)
        if not score:continue
        path=root/'clips'/filename
        try:
            with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb') as f:
                original=os.fstat(f.fileno())
                keys=lambda st:(st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns)
                if not stat.S_ISREG(original.st_mode) or original.st_size!=size:continue
                if hashlib.file_digest(f,'sha256').hexdigest()!=sha or keys(os.fstat(f.fileno()))!=keys(original):
                    continue
            stats['verified']+=1
            if dry_run:continue
            with contextlib.closing(sqlite3.connect(db,timeout=2)) as conn,conn:
                conn.execute('BEGIN IMMEDIATE')
                if keys(path.lstat())!=keys(original):continue
                if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='cortalive_clip_tombstones'").fetchone():
                    if conn.execute("SELECT 1 FROM cortalive_clip_tombstones WHERE clip_id=?",(ident,)).fetchone():
                        continue
                cur=conn.execute("""UPDATE clips SET score=? WHERE id=? AND filename=?
                    AND score=0 AND delivery_origin='vps' AND source_platform=?
                    AND EXISTS (SELECT 1 FROM vps_delivery_receipts r
                        WHERE r.id=clips.id AND r.sha256=? AND r.size=?)""",
                    (score,ident,filename,platform,sha,size))
                stats['updated']+=cur.rowcount
        except (FileNotFoundError,IsADirectoryError):continue
        except OSError as exc:
            if exc.errno!=getattr(__import__('errno'),'ELOOP'):raise
    return stats


def commit(root,stage,manifest,restore_deleted_at=None):
    root,stage=Path(root),Path(stage)
    if stage.parent.resolve()!=(root/'vps-incoming').resolve() or not (root/'next.sqlite3').is_file():
        raise ValueError('invalid staging scope')
    platform=manifest.get('source_platform')
    legacy=platform=='legacy-hybrid'
    source=manifest.get('source_name')
    remote_job=manifest.get('job_id')
    if platform not in ('kick','twitch','youtube','tiktok','legacy-hybrid') or not isinstance(source,str) or not 1<=len(source.strip())<=100:
        raise ValueError('invalid clip source')
    if not isinstance(remote_job,str) or not re.fullmatch(('hybrid' if legacy else '')+'[a-f0-9]{32}',remote_job):
        raise ValueError('invalid source job')
    ident=manifest.get('id','');sha=manifest.get('sha256','');size=manifest.get('size')
    duration=manifest.get('duration');title=manifest.get('title')
    long_native=(not legacy and manifest.get('single_story') is True)
    if (not re.fullmatch('[a-f0-9]{32}',ident) or not re.fullmatch('[a-f0-9]{64}',sha)
        or type(size) is not int or not 0<size<=384*1024*1024 or not isinstance(title,str)
        or type(duration) not in (int,float) or not math.isfinite(duration) or duration<.5 or (not long_native and duration>(301 if legacy else 600.5))):
        raise ValueError('invalid manifest')
    created=manifest.get('created') if legacy else None
    if legacy and (not re.fullmatch('hybrid-'+ident+r'-[a-f0-9]{12}\.mp4',str(manifest.get('filename','')))
        or type(created) not in (int,float) or not math.isfinite(created) or not 0<created<=time.time()+300):
        raise ValueError('invalid hybrid provenance')
    fd=os.open(stage,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,'rb') as f:
        if os.fstat(f.fileno()).st_size!=size or hashlib.file_digest(f,'sha256').hexdigest()!=sha:
            raise ValueError('video digest mismatch')
        os.fsync(f.fileno())
    probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration:stream=codec_type,width,height','-of','json',str(stage)],timeout=10))
    width,height=(640,360) if legacy else (720,1280)
    if (abs(float(probe['format']['duration'])-duration)>.5
        or not any(s.get('codec_type')=='audio' for s in probe['streams'])
        or not any(s.get('width')==width and s.get('height')==height for s in probe['streams'])):
        raise ValueError('invalid media')
    dest=root/'clips';dest.mkdir(mode=0o700,exist_ok=True);fsync_dir(root)
    out=dest/(ident+'.mp4');linked=False
    try:
     with contextlib.closing(sqlite3.connect(root/'next.sqlite3')) as d:
      d.execute('PRAGMA foreign_keys=ON');d.execute('PRAGMA synchronous=FULL')
      d.execute('BEGIN IMMEDIATE')
      if 'delivery_origin' not in {r[1] for r in d.execute('PRAGMA table_info(clips)')}:
       d.execute("ALTER TABLE clips ADD COLUMN delivery_origin TEXT NOT NULL DEFAULT ''")
      d.execute('CREATE TABLE IF NOT EXISTS vps_delivery_receipts (id TEXT PRIMARY KEY REFERENCES clips(id),sha256 TEXT NOT NULL,size INTEGER NOT NULL,received REAL NOT NULL)')
      existing=d.execute('select filename,delivery_origin from clips where id=?',(ident,)).fetchone()
      if existing:
       if existing!=(out.name,'vps') or d.execute('select sha256,size from vps_delivery_receipts where id=?',(ident,)).fetchone()!=(sha,size):
        raise ValueError('id conflict')
       with out.open('rb') as f:
        if out.is_symlink() or out.stat().st_size!=size or hashlib.file_digest(f,'sha256').hexdigest()!=sha:
         raise ValueError('stored copy does not match receipt')
       d.rollback();return 'already'
      if d.execute("select 1 from sqlite_master where type='table' and name='cortalive_clip_tombstones'").fetchone():
       removed=d.execute('SELECT deleted FROM cortalive_clip_tombstones WHERE clip_id=?',(ident,)).fetchone()
       if removed:
        if not legacy or restore_deleted_at is None or removed[0]!=restore_deleted_at:
         raise ValueError('clip was deleted')
        d.execute('DELETE FROM cortalive_clip_tombstones WHERE clip_id=? AND deleted=?',(ident,restore_deleted_at))
      fd=os.open(out,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
      linked=True
      copied=hashlib.sha256();remaining=size
      with os.fdopen(fd,'wb') as dst, os.fdopen(os.open(stage,os.O_RDONLY|os.O_NOFOLLOW),'rb') as src:
       while remaining:
        b=src.read(min(remaining,256*1024))
        if not b:raise ValueError('incomplete copy')
        copied.update(b);dst.write(b);remaining-=len(b)
       if src.read(1) or copied.hexdigest()!=sha:raise ValueError('changed copy')
       dst.flush();os.fsync(dst.fileno())
      fsync_dir(dest)
      now=time.time();job='hybrid-vps-'+remote_job
      d.execute('INSERT OR IGNORE INTO jobs(id,url,platform,state,message,created,updated) VALUES(?,?,?,?,?,?,?)',
        (job,'',platform,'DONE','Clipe recebido da VPS',now,now))
      d.execute('INSERT INTO clips(id,job_id,filename,title,score,duration,created,source_name,source_platform,capture_accepted,delivery_origin) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
        (ident,job,out.name,title[:160],manifest_score(manifest),duration,created if legacy else now,source.strip(),platform,0,'vps'))
      d.execute('INSERT INTO vps_delivery_receipts VALUES (?,?,?,?)',(ident,sha,size,now))
      if long_native:
       d.execute('CREATE TABLE IF NOT EXISTS single_story_receipts_outbox (id TEXT PRIMARY KEY,sha256 TEXT NOT NULL,size INTEGER NOT NULL)')
       d.execute('INSERT OR IGNORE INTO single_story_receipts_outbox VALUES(?,?,?)',(ident,sha,size))
      d.commit()
     linked=False
    finally:
     if linked:out.unlink(missing_ok=True);fsync_dir(dest)
    return 'new'

def inbox_rows(fetch):
    """Read ascending keyset pages; keep compatibility with paired v1 VPS."""
    from urllib.error import HTTPError
    from urllib.parse import urlencode
    endpoint='/api/vps-inbox/page'
    try:page=fetch(endpoint)
    except HTTPError as exc:
        if exc.code!=404:raise
        exc.close()
        page=fetch('/api/vps-inbox')
        rows=page.get('clips')
        if page.get('version')==1 and isinstance(rows,list) and len(rows)<=125:
            yield from reversed(rows)
        return
    last=None
    while True:
        if not isinstance(page,dict) or page.get('version')!=2:return
        rows=page.get('clips')
        if not isinstance(rows,list) or len(rows)>(125 if last is None else 100):return
        nxt=page.get('next')
        if nxt is not None:
            if not rows or not isinstance(nxt,dict) or set(nxt)!={'after','id'}:return
            after,ident=nxt['after'],nxt['id']
            if not isinstance(after,str) or not isinstance(ident,str) or not re.fullmatch('[a-f0-9]{32}',ident):return
            try:when=float(after)
            except ValueError:return
            if not math.isfinite(when) or when<0:return
            pos=(when,ident)
            end=rows[-1]
            if not isinstance(end,dict) or pos!=(end.get('created'),end.get('id')) or (last is not None and pos<=last):return
        yield from rows
        if nxt is None:return
        last=pos
        page=fetch(endpoint+'?'+urlencode(nxt))

def flush_story_receipts(root,cfg,post):
    with contextlib.closing(sqlite3.connect(root/'next.sqlite3',timeout=.5)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='single_story_receipts_outbox'").fetchone():
            return
        rows=db.execute("SELECT id,sha256,size FROM single_story_receipts_outbox ORDER BY rowid LIMIT 4").fetchall()
        for ident,sha,size in rows:
            if not local_receipt(root,ident):continue
            try:
                file=root/'clips'/(ident+'.mp4')
                fd=os.open(file,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
                with os.fdopen(fd,'rb') as stream:
                    before=os.fstat(stream.fileno())
                    if not stat.S_ISREG(before.st_mode) or before.st_size!=size:continue
                    actual=hashlib.file_digest(stream,'sha256').hexdigest()
                    after=os.fstat(stream.fileno())
                live=file.lstat()
                if (actual!=sha or (before.st_ino,before.st_size,before.st_mtime_ns,before.st_ctime_ns)!=
                    (live.st_ino,live.st_size,live.st_mtime_ns,live.st_ctime_ns) or
                    after.st_ctime_ns!=before.st_ctime_ns):continue
                response=post(cfg,'/api/vps-inbox/'+ident+'/received',
                              json.dumps({'sha256':sha,'size':size}).encode('ascii'),{'Content-Type':'application/json'})
            except (OSError,ValueError):continue
            if response=={'ok':True,'clip_id':ident,'sha256':sha,'size':size}:
                with db:db.execute('DELETE FROM single_story_receipts_outbox WHERE id=? AND sha256=? AND size=?',(ident,sha,size))

def pull_once(root,cfg,fetch_manifest=None,fetch_bytes=None,legacy_only=False,legacy_restore=None):
    import shutil,tempfile
    if fetch_manifest is None or fetch_bytes is None:
        from .remote_render import json_request,request
        if not legacy_only:flush_story_receipts(root,cfg,json_request)
        fetch_manifest=lambda path:json_request(cfg,path)
        fetch_bytes=lambda path:request(cfg,path)
    from urllib.error import HTTPError
    with contextlib.closing(sqlite3.connect(root/'next.sqlite3')) as db:
        installed={r[0] for r in db.execute('SELECT id FROM clips')}
        if db.execute("select 1 from sqlite_master where type='table' and name='vps_delivery_receipts'").fetchone():
            installed.update(r[0] for r in db.execute('SELECT id FROM vps_delivery_receipts'))
    for x in inbox_rows(fetch_manifest):
        ident=x.get('id','') if isinstance(x,dict) else ''
        if not isinstance(ident,str) or not re.fullmatch('[a-f0-9]{32}',ident) or ident in installed:continue
        from publisher_local.export_registry import clip_deleted
        restore_deleted_at=(legacy_restore or {}).get(ident) if legacy_only else None
        if clip_deleted(root,ident) and restore_deleted_at is None:continue
        try:m=fetch_manifest('/api/vps-inbox/'+ident+'/manifest')
        except HTTPError as exc:
            if exc.code in (404,409):
                exc.close()
                continue  # ephemeral race/incomplete clip must not block other clips
            raise
        legacy=m.get('source_platform')=='legacy-hybrid'
        if legacy_only and not legacy:continue
        size=m.get('size');sha=m.get('sha256','')
        if m.get('id')!=ident or type(size) is not int or not 0<size<=384*1024*1024 or not re.fullmatch('[a-f0-9]{64}',sha):
            return False
        if shutil.disk_usage(root).free-size*2<5*1024**3:return False
        incoming=root/'vps-incoming';incoming.mkdir(mode=0o700,exist_ok=True)
        fd,path=tempfile.mkstemp(prefix=ident+'-',suffix='.part',dir=incoming)
        ticket=object()
        _set_delivery(root,ticket,ident,'start')
        try:
            with os.fdopen(fd,'wb') as f,fetch_bytes(('/api/vps-inbox/' if legacy else '/api/clips/')+ident+'/video') as r:
                rem=size;h=hashlib.sha256();read=getattr(r,'read1',r.read)
                seen=0; emitted_at=0.
                while rem:
                    b=read(min(rem,256*1024))
                    if not b:raise IOError('truncated VPS clip')
                    f.write(b);h.update(b);rem-=len(b)
                    now=time.monotonic()
                    if not rem:
                        f.flush()
                        _set_delivery(root,ticket,ident,'verifying')
                    elif not seen or now-emitted_at>=.35:
                        f.flush()
                        seen=f.tell();emitted_at=now
                        _set_delivery(root,ticket,ident,'receiving',seen,size)
                if r.read(1) or h.hexdigest()!=sha:raise IOError('VPS clip hash mismatch')
                f.flush();os.fsync(f.fileno())
            saved=commit(root,Path(path),m,restore_deleted_at=restore_deleted_at) in ('new','already')
            _set_delivery(root,ticket,ident,'clear' if saved else 'retrying')
            return saved
        except Exception:
            _set_delivery(root,ticket,ident,'retrying')
            raise
        finally:Path(path).unlink(missing_ok=True)
    return False

def cleanup_received_partials(root):
    """Discard only old, redundant incomplete downloads with durable proof.
    No final clip, source segment, active transfer or symlink is touched.
    """
    import stat
    root=Path(root);folder=root/'vps-incoming';dbpath=root/'next.sqlite3'
    if not dbpath.is_file() or dbpath.is_symlink() or folder.is_symlink():return 0,0
    freed=removed=0
    try:
        fd=os.open(folder,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:
            with sqlite3.connect(dbpath.resolve().as_uri()+'?mode=ro',uri=True,timeout=2) as db:
                with os.scandir(fd) as entries:
                    for entry in entries:
                        if removed>=32:break
                        m=re.fullmatch(r'([a-f0-9]{32})-[A-Za-z0-9_]{1,32}\.part',entry.name)
                        if not m:continue
                        try:
                            a=entry.stat(follow_symlinks=False)
                            if not stat.S_ISREG(a.st_mode) or a.st_nlink!=1 or time.time()-a.st_mtime<7200:continue
                            ident=m[1]
                            # Require both a completed delivery and a removal
                            # record: this partial cannot be the only copy of
                            # a clip still awaiting its first delivery.
                            if not db.execute('SELECT 1 FROM vps_delivery_receipts WHERE id=?',(ident,)).fetchone():continue
                            if not db.execute('SELECT 1 FROM cortalive_clip_tombstones WHERE clip_id=?',(ident,)).fetchone():continue
                            b=os.stat(entry.name,dir_fd=fd,follow_symlinks=False)
                            if (a.st_ino,a.st_dev,a.st_size,a.st_mtime_ns,a.st_nlink)!=(b.st_ino,b.st_dev,b.st_size,b.st_mtime_ns,b.st_nlink):continue
                            os.unlink(entry.name,dir_fd=fd);removed+=1;freed+=a.st_size
                        except (OSError,ValueError):continue
        finally:os.close(fd)
    except (OSError,sqlite3.Error):pass
    return removed,freed

def run(root):
    from .remote_render import client_config
    last_cleanup=0.
    while (root/'vps-receiver-only.enabled').is_file():
        if time.monotonic()-last_cleanup>=1800 or not last_cleanup:
            removed,freed=cleanup_received_partials(root);last_cleanup=time.monotonic()
            if removed:print('VPS redundant partial cleanup:',removed,freed,flush=True)
        try:
            cfg=client_config()
            if cfg:pull_once(root,cfg)
        except Exception as exc:
            print('VPS receiver:',type(exc).__name__,flush=True)
        time.sleep(120)
