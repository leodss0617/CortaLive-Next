"""Private two-hour recovery for the phone's managed clip library."""
from __future__ import annotations
import contextlib, hashlib, json, math, os, re, sqlite3, time, shutil, tempfile
from pathlib import Path

TTL=7200
def _db(root):
    c=sqlite3.connect(Path(root)/'next.sqlite3',timeout=8)
    c.row_factory=sqlite3.Row
    c.execute("""CREATE TABLE IF NOT EXISTS clip_trash(
       id TEXT PRIMARY KEY, snapshot TEXT NOT NULL, receipt TEXT,
       sha256 TEXT NOT NULL,size INTEGER NOT NULL,expires REAL NOT NULL)""")
    c.execute('CREATE TABLE IF NOT EXISTS cortalive_clip_tombstones(clip_id TEXT PRIMARY KEY,deleted REAL NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS clip_trash_remote_state(id TEXT PRIMARY KEY,attempted REAL NOT NULL,done INTEGER NOT NULL DEFAULT 0)')
    c.commit()
    return c
def _ident(ident):
    if not isinstance(ident,str) or not re.fullmatch('[a-f0-9]{32}',ident):
        raise ValueError('Clipe inválido.')
    return ident
def _folder(root):
    p=Path(root)/'clip-trash'
    if p.is_symlink():raise ValueError('Lixeira inválida.')
    p.mkdir(mode=0o700,exist_ok=True)
    return p
def _file(root,ident):return _folder(root)/(_ident(ident)+'.mp4')
def _hash(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def _matches(p,sha,size):
    return not p.is_symlink() and p.is_file() and p.stat().st_size==size and _hash(p)==sha
def _copy_verified(src,dst,sha,size):
    fd,name=tempfile.mkstemp(prefix='.trash-copy-',dir=dst.parent)
    tmp=Path(name)
    try:
        with os.fdopen(fd,'wb') as f,src.open('rb') as sf:
            shutil.copyfileobj(sf,f,1024*1024);f.flush();os.fsync(f.fileno())
        if not _matches(tmp,sha,size):raise ValueError('Cópia não conferiu. Clipe preservado.')
        if dst.exists() or dst.is_symlink():raise ValueError('Conflito no destino. Clipe preservado.')
        os.replace(tmp,dst)
        # Directory fsync is supported by Termux private storage.
        df=os.open(dst.parent,os.O_RDONLY)
        try:os.fsync(df)
        finally:os.close(df)
    finally:tmp.unlink(missing_ok=True)
def _source(root,name):
    if not isinstance(name,str) or Path(name).name!=name or not name.lower().endswith('.mp4'):
        raise ValueError('Nome do clipe inválido.')
    folder=Path(root)/'clips'
    if folder.is_symlink():raise ValueError('Pasta de cortes inválida.')
    p=folder/name
    if p.is_symlink():raise ValueError('Arquivo de clipe inválido.')
    return p
def _exists(c,ident):return bool(c.execute('SELECT 1 FROM clips WHERE id=?',(ident,)).fetchone())
def _marked(c,ident):return bool(c.execute('SELECT 1 FROM cortalive_clip_tombstones WHERE clip_id=?',(ident,)).fetchone())
def _drop(c,root,ident):
    backup=_file(root,ident)
    if backup.is_symlink():raise ValueError('Arquivo de lixeira inválido.')
    backup.unlink(missing_ok=True)
    c.execute('DELETE FROM clip_trash WHERE id=?',(ident,))
    c.execute('DELETE FROM clip_trash_remote_state WHERE id=?',(ident,))
def prepare(root,ident,now=None):
    now=time.time() if now is None else now
    ident=_ident(ident);backup=_file(root,ident)
    with contextlib.closing(_db(root)) as c:
        c.execute('BEGIN IMMEDIATE')
        old=c.execute('SELECT * FROM clip_trash WHERE id=?',(ident,)).fetchone()
        row=c.execute('SELECT * FROM clips WHERE id=?',(ident,)).fetchone()
        if not row:
            if old and old['expires']>now and backup.is_file() and not backup.is_symlink() and _marked(c,ident):
                c.rollback();return old['expires']
            raise ValueError('Clipe não encontrado.')
        snapshot=dict(row);source=_source(root,snapshot['filename'])
        if not source.is_file():raise ValueError('Arquivo do clipe não encontrado.')
        if c.execute('SELECT 1 FROM clips WHERE filename=? AND id<>?',(snapshot['filename'],ident)).fetchone():
            raise ValueError('Arquivo compartilhado por outro clipe.')
        sha=_hash(source);size=source.stat().st_size
        if size<=0:raise ValueError('Arquivo de clipe vazio.')
        receipt=None
        if snapshot.get('delivery_origin')=='vps':
            v=c.execute('SELECT * FROM vps_delivery_receipts WHERE id=?',(ident,)).fetchone()
            if not v or v['sha256']!=sha or v['size']!=size:raise ValueError('Recibo da VPS não confere. Clipe preservado.')
            receipt=dict(v)
        if old:
            if old['expires']>now and _matches(backup,sha,size):
                c.rollback();return old['expires']
            _drop(c,root,ident)
        if backup.exists() or backup.is_symlink():
            if not _matches(backup,sha,size):raise ValueError('Conflito na lixeira. Clipe preservado.')
        else:_copy_verified(source,backup,sha,size)
        expiry=now+TTL
        c.execute('INSERT INTO clip_trash VALUES(?,?,?,?,?,?)',(ident,json.dumps(snapshot,ensure_ascii=False),json.dumps(receipt) if receipt else None,sha,size,expiry))
        c.commit()
        return expiry
def entries(root,now=None):
    now=time.time() if now is None else now
    result=[]
    with contextlib.closing(_db(root)) as c:
        for r in c.execute('SELECT * FROM clip_trash WHERE expires>? ORDER BY expires DESC',(now,)):
            if _exists(c,r['id']) or not _marked(c,r['id']):continue
            backup=_file(root,r['id'])
            if backup.is_symlink() or not backup.is_file() or backup.stat().st_size!=r['size']:continue
            row=json.loads(r['snapshot'])
            result.append(dict(id=r['id'],title=row['title'],duration=row['duration'],score=row['score'],source_name=row.get('source_name',''),remaining_seconds=max(0,int(math.ceil(r['expires']-now))),expires=r['expires']))
    return result
def restore(root,ident,now=None):
    now=time.time() if now is None else now
    ident=_ident(ident)
    with contextlib.closing(_db(root)) as c:
        c.execute('BEGIN IMMEDIATE')
        r=c.execute('SELECT * FROM clip_trash WHERE id=?',(ident,)).fetchone()
        if not r or now>=r['expires']:raise ValueError('O prazo de duas horas terminou.')
        if _exists(c,ident) or not _marked(c,ident):raise ValueError('O clipe já está na biblioteca.')
        row=json.loads(r['snapshot'])
        media=_file(root,ident);dest=_source(root,row['filename'])
        if media.is_symlink() or not media.is_file() or media.stat().st_size!=r['size'] or _hash(media)!=r['sha256']:
            raise ValueError('Cópia da lixeira inválida.')
        if c.execute('SELECT 1 FROM clips WHERE filename=?',(row['filename'],)).fetchone():raise ValueError('Arquivo já está em uso.')
        if dest.exists():
            if not _matches(dest,r['sha256'],r['size']):raise ValueError('Já existe outro arquivo neste local.')
        else:_copy_verified(media,dest,r['sha256'],r['size'])
        cols=[v['name'] for v in c.execute('PRAGMA table_info(clips)') if v['name'] in row]
        if row.get('id')!=ident or not cols:raise ValueError('Registro do clipe inválido.')
        if r['receipt']:
            receipt=json.loads(r['receipt'])
            old=c.execute('SELECT sha256,size FROM vps_delivery_receipts WHERE id=?',(ident,)).fetchone()
            if old and tuple(old)!=(receipt['sha256'],receipt['size']):raise ValueError('Recibo conflitante.')
        c.execute('INSERT INTO clips ('+','.join('"'+k.replace('"','""')+'"' for k in cols)+') VALUES ('+','.join('?' for _ in cols)+')',[row[k] for k in cols])
        if r['receipt']:
            c.execute('INSERT OR IGNORE INTO vps_delivery_receipts(id,sha256,size,received) VALUES(?,?,?,?)',(ident,receipt['sha256'],receipt['size'],receipt['received']))
        c.execute('DELETE FROM cortalive_clip_tombstones WHERE clip_id=?',(ident,))
        c.execute('DELETE FROM clip_trash WHERE id=?',(ident,))
        c.execute('DELETE FROM clip_trash_remote_state WHERE id=?',(ident,))
        c.commit()
        try:media.unlink(missing_ok=True)
        except OSError:pass
        return {k:v for k,v in row.items() if k!='transcript'}
def purge(root,remote,now=None):
    now=time.time() if now is None else now
    # Remote deletion is immediate; the two-hour grace is only for the local copy.
    # The caller holds the engine lock; acknowledgements survive retries/restarts.
    remote_attempts=0
    with contextlib.closing(_db(root)) as c:
        rows=c.execute("""SELECT t.*,COALESCE(s.done,0) AS remote_done
            FROM clip_trash t LEFT JOIN clip_trash_remote_state s ON s.id=t.id
            ORDER BY COALESCE(s.attempted,0),t.expires""").fetchall()
        for r in rows:
            ident=r['id'];expired=r['expires']<=now
            if _exists(c,ident) or not _marked(c,ident):
                if expired:_drop(c,root,ident);c.commit()
                continue
            media=_file(root,ident)
            if media.is_symlink():continue
            # An active recovery window must retain an intact-sized local copy.
            if not expired and (not media.is_file() or media.stat().st_size!=r['size']):continue
            done=bool(r['remote_done'])
            if r['receipt'] and not done and remote_attempts<5:
                remote_attempts+=1
                c.execute('INSERT OR REPLACE INTO clip_trash_remote_state VALUES(?,?,0)',(ident,now));c.commit()
                try:remote(ident,r['sha256'],r['size'])
                except Exception:pass
                else:
                    c.execute('UPDATE clip_trash_remote_state SET done=1 WHERE id=?',(ident,));c.commit()
                    done=True
            if not expired:continue
            media.unlink(missing_ok=True)
            if r['receipt'] and not done:continue
            c.execute('DELETE FROM clip_trash WHERE id=?',(ident,))
            c.execute('DELETE FROM clip_trash_remote_state WHERE id=?',(ident,));c.commit()
        # A crash after a committed restore may leave only an extra hard link.
        for p in _folder(root).glob('*.mp4'):
            if p.is_symlink() or not re.fullmatch('[a-f0-9]{32}',p.stem):continue
            if not c.execute('SELECT 1 FROM clip_trash WHERE id=?',(p.stem,)).fetchone():
                row=c.execute('SELECT filename FROM clips WHERE id=?',(p.stem,)).fetchone()
                if row:
                    dest=_source(root,row['filename'])
                    if dest.exists() and _matches(dest,_hash(p),p.stat().st_size):p.unlink(missing_ok=True)
def run(root,lock,remote):
    while True:
        try:
            with lock:purge(root,remote)
        except Exception as e:print('TRASH_CLEANUP_RETRY',type(e).__name__,flush=True)
        time.sleep(10)
