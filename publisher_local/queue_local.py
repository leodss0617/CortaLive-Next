#!/usr/bin/env python3
"""CortaLive Publisher local-only: read-only discovery, persistent queue, safe exports.
No credentials, cloud storage or network publication in this compatibility stage.
"""
import argparse
import contextlib
import hashlib
import json
import os
import re
from urllib.parse import urlsplit
import sqlite3
import time
from pathlib import Path

SOURCE=Path(os.environ.get('CORTALIVE_DATA',str(Path.home()/'.cortalive-termux')))
HOME=Path(os.environ.get('CORTALIVE_PUBLISHER_HOME',str(Path.home()/'.cortalive-publisher-local')))

def connect_source(source):
    db=sqlite3.connect((source/'next.sqlite3').resolve().as_uri()+'?mode=ro',uri=True,timeout=5)
    db.row_factory=sqlite3.Row
    return db

def audio_render_busy(source):
    """Only active rendering blocks low-priority audio work, not live capture."""
    with contextlib.closing(connect_source(source)) as db:
        if db.execute("SELECT 1 FROM jobs WHERE state='RENDERING' LIMIT 1").fetchone():
            return True
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='marks'").fetchone():
            return bool(db.execute("SELECT 1 FROM marks WHERE status='rendering' LIMIT 1").fetchone())
        return False

def channel_name_from_url(url):
    try:
        p=urlsplit(url or '')
        if p.scheme!='https' or p.username or p.password or p.port not in (None,443):return ''
        host=(p.hostname or '').lower()
        parts=[x for x in p.path.split('/') if x]
        if not parts:return ''
        name=''
        if host in ('kick.com','www.kick.com','twitch.tv','www.twitch.tv','m.twitch.tv') and len(parts)==1:
            if parts[0].lower() not in ('directory','videos','categories','discover','search','settings','downloads','subscriptions','inventory','turbo','following','about','privacy','terms','clips'):name=parts[0]
        elif host in ('youtube.com','www.youtube.com','m.youtube.com','tiktok.com','www.tiktok.com','m.tiktok.com'):
            if parts[0].startswith('@') and (len(parts)==1 or (len(parts)==2 and parts[1]=='live')):name=parts[0][1:]
        return name if re.fullmatch(r'[A-Za-z0-9_.-]{2,70}',name) else ''
    except (TypeError,ValueError):return ''

def source_identity(db,row):
    """Use only clip metadata or the exact parent job; never a global last streamer."""
    row=dict(row)
    name=str(row.get('source_name') or '').strip()
    if name and name.casefold() not in ('clipe','origem não identificada'):return name[:70]
    job=row.get('job_id')
    if not job:return ''
    tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if 'channel_streams' in tables:
        rows=db.execute("SELECT DISTINCT channel_name FROM channel_streams WHERE job_id=? AND trim(channel_name)<>''",(job,)).fetchall()
        if len(rows)==1:return str(rows[0][0]).strip()[:70]
    if 'jobs' in tables:
        cols={r[1] for r in db.execute('PRAGMA table_info(jobs)')}
        if {'id','url'}<=cols:
            parent=db.execute('SELECT url FROM jobs WHERE id=?',(job,)).fetchone()
            if parent:return channel_name_from_url(parent[0])
    return ''

def clip_path(source,name):
    root=(source/'clips').resolve()
    if not isinstance(name,str) or Path(name).name!=name or not name.lower().endswith('.mp4'):
        raise ValueError('Nome inválido')
    p=root/name
    if p.is_symlink() or not p.is_file() or p.resolve().parent!=root:
        raise ValueError('Arquivo indisponível')
    return p

def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()

class Queue:
    def __init__(self,home=HOME,source=SOURCE):
        self.home,self.source=Path(home),Path(source)
        self.home.mkdir(mode=0o700,parents=True,exist_ok=True)
        self.db=sqlite3.connect(self.home/'queue.sqlite3',timeout=8)
        self.db.row_factory=sqlite3.Row
        self.db.executescript('''CREATE TABLE IF NOT EXISTS clips(
            id TEXT PRIMARY KEY, filename TEXT NOT NULL,digest TEXT UNIQUE NOT NULL,
            score REAL NOT NULL,duration REAL NOT NULL,caption TEXT NOT NULL,
            created REAL NOT NULL,state TEXT NOT NULL DEFAULT 'REVIEW',
            source_name TEXT NOT NULL DEFAULT '',note TEXT NOT NULL DEFAULT '');
            CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);''')
        self.db.execute("INSERT OR IGNORE INTO settings VALUES('since',?)",(str(time.time()),))
        self.db.commit()
    def scan(self):
        since=float(self.db.execute("SELECT value FROM settings WHERE key='since'").fetchone()[0])
        with contextlib.closing(connect_source(self.source)) as src:
            rows=[dict(r) for r in src.execute("""SELECT *
              FROM clips WHERE created>=? AND score>=85 AND duration BETWEEN 89 AND 151
              ORDER BY created ASC,id ASC""",(since,))]
            for row in rows:row['source_name']=source_identity(src,row)
        for row in rows:
            if self.db.execute('SELECT 1 FROM clips WHERE id=?',(row['id'],)).fetchone():
                if row['source_name']:
                    self.db.execute("UPDATE clips SET source_name=? WHERE id=? AND state IN ('REVIEW','READY') AND (trim(source_name)='' OR lower(source_name) IN ('clipe','origem não identificada'))",(row['source_name'],row['id']))
                continue
            try:
                p=clip_path(self.source,row['filename'])
                st=p.stat()
                if st.st_size<=0:continue
                sha=digest(p)
                if (p.stat().st_size,p.stat().st_mtime_ns)!=(st.st_size,st.st_mtime_ns):continue
            except (OSError,ValueError):continue
            title=' '.join(str(row['title'] or 'Destaque da live').split())[:180]
            name=' '.join(str(row['source_name'] or '').split())[:70]
            caption=title+(' — '+name if name else '')+' #Clipes #Lives'
            self.db.execute("""INSERT OR IGNORE INTO clips
                (id,filename,digest,score,duration,caption,created,source_name)
                VALUES(?,?,?,?,?,?,?,?)""",
                (row['id'],row['filename'],sha,row['score'],row['duration'],caption,row['created'],name))
        self.db.commit()
        try:
            from publisher_local.hybrid_client import load_config
            from publisher_local.hybrid_sync import HybridOutbox
            if load_config(self.home).get('enabled') is True and load_config(self.home).get('media_consent') is True:
                by_id={row['id']:row for row in rows}
                outbox=HybridOutbox(self.home/'queue.sqlite3')
                try:
                    for clip in self.db.execute("SELECT id,filename,digest,score,duration,caption,source_name,created FROM clips WHERE state IN ('REVIEW','READY')"):
                        if outbox.has_source_candidate(clip['id']):continue
                        source_row=by_id.get(clip['id'])
                        if not source_row:continue
                        payload={'filename':clip['filename'],'title':str(source_row.get('title') or clip['caption']).strip()[:180],
                            'score':float(clip['score']),'duration':float(clip['duration']),
                            'source_name':str(clip['source_name'] or source_row.get('source_name') or '')[:70],
                            'transcript':str(source_row.get('transcript') or '')[:5000],
                            'source_job_id':str(source_row.get('job_id') or '')[:160],
                            'sequence_start':source_row.get('sequence_start'),
                            'sequence_connection':str(source_row.get('sequence_connection') or '')[:100],
                            'media_consent':True}
                        outbox.enqueue_candidate(clip['id'],clip['digest'],payload,now=time.time())
                finally:outbox.close()
        except (OSError,sqlite3.Error,ValueError,TypeError):
            # Capture and render remain independent of the optional VPS sync.
            pass
    def rows(self):
        return self.db.execute('SELECT * FROM clips ORDER BY score DESC,created ASC').fetchall()
    def approve(self,ident):
        row=self.db.execute('SELECT * FROM clips WHERE id=?',(ident,)).fetchone()
        if not row or row['state']!='REVIEW':raise ValueError('Clipe não está em revisão')
        if digest(clip_path(self.source,row['filename']))!=row['digest']:
            raise ValueError('Vídeo alterado')
        self.db.execute("UPDATE clips SET state='READY' WHERE id=? AND state='REVIEW'",(ident,))
        self.db.commit()
    def summary(self):
        return {'mode':'LOCAL_ONLY','automatic_publication':False,
                'counts':{r[0]:r[1] for r in self.db.execute('SELECT state,COUNT(*) FROM clips GROUP BY state')}}
    def export(self,ident):
        row=self.db.execute('SELECT * FROM clips WHERE id=? AND state=?',(ident,'READY')).fetchone()
        if not row:raise ValueError('Clipe precisa de aprovação')
        p=clip_path(self.source,row['filename'])
        if digest(p)!=row['digest']:raise ValueError('Vídeo alterado')
        return {'video':str(p),'caption':row['caption'],'score':row['score'],
                'state':'READY','publication':'NOT_SENT'}

def main():
    os.umask(0o077)
    p=argparse.ArgumentParser(description='Publisher local — fase de compatibilidade')
    p.add_argument('command',choices=['scan','status','approve','export'])
    p.add_argument('id',nargs='?')
    args=p.parse_args()
    q=Queue()
    try:
        if args.command=='scan':q.scan()
        elif args.command=='approve':
            if not args.id:raise ValueError('Informe o ID')
            if input('Confirma autorização para republicar este vídeo e seu áudio? Digite AUTORIZO: ')=='AUTORIZO':
                q.approve(args.id)
        elif args.command=='export':
            print(json.dumps(q.export(args.id),ensure_ascii=False));return
        print(json.dumps(q.summary(),ensure_ascii=False))
        for r in q.rows():print(r['id'],r['state'],r['score'],r['caption'])
    finally:q.db.close()

if __name__=='__main__':main()
