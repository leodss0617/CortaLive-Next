"""Read-only metadata for the CortaLive library filters."""
import contextlib
import re
import sqlite3
from pathlib import Path

def _ids(rows):
    return list(dict.fromkeys(r['id'] for r in rows if isinstance(r.get('id'),str) and re.fullmatch(r'[a-f0-9]{32}',r['id'])))

def _batches(ids):
    for i in range(0,len(ids),180):
        group=ids[i:i+180]
        yield ','.join('?' for _ in group),group

def _rewrites(qry,root,ids):
    ready=set()
    folder=Path(root)/'edits'
    if folder.is_symlink():return ready
    for sql,group in _batches(ids):
        for row in qry("SELECT parent_id,id FROM clip_edits WHERE state='done' AND parent_id IN ("+sql+")",group):
            name=row.get('id')
            if not isinstance(name,str) or not re.fullmatch('[a-f0-9]{32}',name):continue
            path=folder/(name+'.mp4')
            if not path.is_symlink() and path.is_file():ready.add(row['parent_id'])
    return ready

def _publications(path,ids):
    if path is None:return {},False
    path=Path(path)
    if not path.is_file() or path.is_symlink():return {},False
    values={}
    try:
        with contextlib.closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=.4)) as db:
            db.execute('PRAGMA query_only=ON')
            schema={row[1] for row in db.execute('pragma table_info(clips)')}
            subs={row[1] for row in db.execute('pragma table_info(zernio_submissions)')}
            if not {'id','state','digest'}<=schema or not {'clip_id','state','digest'}<=subs:return values,False
            for sql,group in _batches(ids):
                for clip,state in db.execute("SELECT c.id,s.state FROM clips c JOIN zernio_submissions s ON c.id=s.clip_id AND c.digest=s.digest WHERE c.id IN ("+sql+")",group):
                    if isinstance(state,str) and state:values[clip]=state
        return values,True
    except (sqlite3.Error,OSError):
        return {},False

def add_filter_metadata(rows,qry,root,publisher_db=None):
    """Mark ready alternatives and confirmed publications; never scan or write publisher state."""
    ids=_ids(rows)
    edited=_rewrites(qry,root,ids)
    published,available=_publications(publisher_db,ids)
    digests={}
    if publisher_db is not None:
        try:
            for sql,group in _batches(ids):
                for receipt in qry("SELECT id,sha256 FROM vps_delivery_receipts WHERE id IN ("+sql+")",group):
                    digests[receipt['id']]=receipt['sha256']
        except sqlite3.Error:digests={}
    from publisher_local.editorial_policy import reviewed_metadata
    for row in rows:
        ident=row.get('id')
        row['reedited']=ident in edited
        row['published']=published.get(ident)=='PUBLISHED'
        row['publication_known']=available
        if row.get('delivery_origin')=='vps' and not row.get('series_title') and row.get('id') in digests:
            proof=reviewed_metadata(row,digests[row['id']],row.get('source_name'),row.get('title'))
            if proof:row['suggested_title']=proof['title']
    return available
