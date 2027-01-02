"""Reuse existing VPS speech metadata over the already paired, authenticated CortaLive connection.
Never uploads media, approves, or publishes; bind each transcript to its local delivery receipt.
"""
import contextlib, json, re, time
from urllib.parse import urlencode
from publisher_local.metadata import reusable_transcript, usable_fragments
from publisher_local.queue_local import connect_source, clip_path, digest

def reuse(q, fetch_rows, fetch_manifest, *, now=None):
    now=time.time() if now is None else now
    with contextlib.closing(connect_source(q.source)) as src:
        if not src.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='vps_delivery_receipts'").fetchone():return 0
        receipts={r['id']:dict(r) for r in src.execute("""SELECT c.id,c.filename,c.duration,c.source_platform,r.sha256,r.size
            FROM clips c JOIN vps_delivery_receipts r ON c.id=r.id
            WHERE c.delivery_origin='vps'""")}
    candidates={r['id']:dict(r) for r in q.db.execute("""SELECT c.id,c.filename,c.digest,c.duration,c.source_platform
        FROM clips c LEFT JOIN publication_transcripts t ON t.clip_id=c.id AND t.digest=c.digest
        WHERE c.state IN ('REVIEW','READY') AND (t.text IS NULL OR trim(t.text)='')
        AND NOT EXISTS (SELECT 1 FROM zernio_submissions s WHERE s.clip_id=c.id)""") if r['id'] in receipts}
    if not candidates:return 0
    completed=0
    for remote in fetch_rows():
        if not isinstance(remote,dict):continue
        ident=remote.get('id')
        if not isinstance(ident,str) or not re.fullmatch('[a-f0-9]{32}',ident) or ident not in candidates:continue
        row=candidates[ident]; rec=receipts[ident]
        if row['filename']!=ident+'.mp4' or remote.get('filename')!=row['filename'] or rec['filename']!=row['filename'] or row['digest']!=rec['sha256'] or remote.get('source_platform')!=rec['source_platform']:continue
        try:
            if abs(float(remote['duration'])-float(row['duration']))>.5 or abs(float(rec['duration'])-float(row['duration']))>.5:continue
            raw=remote.get('transcript')
            if not isinstance(raw,str) or len(raw)>24000:continue
            text=usable_fragments(raw)
            if not reusable_transcript(text,row['duration']):continue
            m=fetch_manifest(ident)
            if not isinstance(m,dict) or any(m.get(k)!=v for k,v in {'id':ident,'filename':row['filename'],'sha256':row['digest'],'size':rec['size'],'source_platform':rec['source_platform']}.items()):continue
            p=clip_path(q.source,row['filename']); before=p.stat()
            if before.st_size!=rec['size'] or digest(p)!=row['digest'] or (p.stat().st_size,p.stat().st_mtime_ns)!=(before.st_size,before.st_mtime_ns):continue
        except (OSError,ValueError,KeyError,TypeError):continue
        with q.db:
            q.db.execute('BEGIN IMMEDIATE')
            if not q.db.execute("SELECT 1 FROM clips WHERE id=? AND digest=? AND state IN ('REVIEW','READY')",(ident,row['digest'])).fetchone():continue
            if q.db.execute('SELECT 1 FROM zernio_submissions WHERE clip_id=?',(ident,)).fetchone():continue
            q.db.execute('INSERT OR REPLACE INTO publication_transcripts(clip_id,digest,text) VALUES(?,?,?)',(ident,row['digest'],text))
            q.db.execute("INSERT OR REPLACE INTO context_work VALUES(?,?,'DONE',0,0,?)",(ident,row['digest'],now))
            completed+=1
        candidates.pop(ident,None)
        if not candidates:break
    return completed

def tick(q,now=None):
    now=time.time() if now is None else now
    old=q.db.execute("SELECT value FROM settings WHERE key='vps_transcript_last_poll'").fetchone()
    if old and now-float(old[0])<120:return 0
    if not (q.source/'vps-receiver-only.enabled').is_file() or (q.source/'storage-cleanup-release-hold').is_file():return 0
    from publisher_local.hybrid_client import load_config
    from urllib.request import Request, build_opener, HTTPRedirectHandler
    cfg=load_config(q.home)
    if not cfg.get('enabled') or not cfg.get('media_consent'):return 0
    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs):return None
    opener=build_opener(NoRedirect())
    def fetch(path,limit):
        req=Request(cfg['endpoint']+path,headers={'Authorization':'Bearer '+cfg['token'],'X-CortaLive-Hybrid-Protocol':'1','X-CortaLive-Media-Consent':'yes','Accept':'application/json'})
        with opener.open(req,timeout=20) as r:raw=r.read(limit+1)
        if len(raw)>limit:raise ValueError('paired response oversized')
        return json.loads(raw)
    with q.db:q.db.execute("INSERT OR REPLACE INTO settings VALUES('vps_transcript_last_poll',?)",(str(now),))
    def pages():
        path='/api/clip-library-page'
        for _ in range(4):
            page=fetch(path,2097152); rows=page.get('clips')
            if not isinstance(rows,list) or len(rows)>50:return
            yield from rows
            cursor=page.get('next')
            if not isinstance(cursor,dict) or set(cursor)!={'before','id'}:return
            path='/api/clip-library-page?'+urlencode(cursor)
    from publisher_local.editorial_policy import required,sync
    if required(q):
        records=list(pages())
        sync(q,records)
        try:
            from publisher_local.audience_sync import sync_reports
            sync_reports(q,records)
        except (OSError,ValueError,TypeError,sqlite3.Error):pass
        return reuse(q,lambda:records,lambda ident:fetch('/api/vps-inbox/'+ident+'/manifest',65536),now=now)
    return reuse(q,pages,lambda ident:fetch('/api/vps-inbox/'+ident+'/manifest',65536),now=now)
