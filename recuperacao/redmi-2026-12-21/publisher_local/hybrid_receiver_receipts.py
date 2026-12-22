"""Confirm already completed local deletes on a receiver with no sender peer.

Never removes media. A missing proof leaves the entry pending.
"""
from contextlib import closing
import os
import re
import sqlite3
import time
from pathlib import Path

CLIP_ID = re.compile('[a-f0-9]{32}')

def _exists(path):
    return os.path.lexists(path)

def _connect(path, mode):
    if not path.is_file() or path.is_symlink():
        raise ValueError('Banco do receptor não verificado')
    return sqlite3.connect(path.as_uri()+'?mode='+mode,uri=True,timeout=2.)

def _remaining_media(s, ident, recorded_path):
    if recorded_path is not None and (not recorded_path or not Path(recorded_path).is_absolute() or _exists(recorded_path)):
        return True
    if _exists(s/'remote-renders'/ident):
        return True
    sites=((s/'hybrid-proxy',ident+'-*'),(s/'hybrid-proxy'/'incoming',ident+'-*'),(s/'clips','hybrid-'+ident+'-*'))
    for parent,pattern in sites:
        if _exists(parent) and (not parent.is_dir() or parent.is_symlink() or parent.resolve()!=parent):
            return True
        if any(parent.glob(pattern)):
            return True
    return False

def reconcile(home, source, *, apply=False, now=None):
    """Dry-run by default; writes receiver tombstones/receipts only when proved."""
    h=Path(home).absolute()
    s=Path(source).absolute()
    marker=s/'worker-only.enabled'
    result={'ready':0,'held':0,'done':0,'receiver_tombstone_present':0}
    if (h.resolve()!=h or s.resolve()!=s or not marker.is_file() or marker.is_symlink()
        or _exists(h/'hybrid.json')):
        return result
    mode='rw' if apply else 'ro'
    with (closing(_connect(h/'queue.sqlite3',mode)) as q,
          closing(_connect(s/'next.sqlite3','ro')) as src,
          closing(_connect(s/'hybrid.sqlite3',mode)) as receiver):
        if apply and not q.execute("SELECT 1 FROM hybrid_events WHERE action='DELETE' AND state='PENDING' AND attempts=0 LIMIT 1").fetchone():
            return result
        if apply:
            # Serialize with incoming receiver transactions before checking
            # candidate/upload records and creating an idempotent tombstone.
            receiver.execute('BEGIN IMMEDIATE')
            q.execute('PRAGMA busy_timeout=2000')
            q.execute('BEGIN IMMEDIATE')
        rows=q.execute("""SELECT e.event_id,e.clip_id,t.created
            FROM hybrid_events e JOIN hybrid_tombstones t
              ON t.clip_id=e.clip_id AND t.event_id=e.event_id
            WHERE e.action='DELETE' AND e.state='PENDING' AND e.attempts=0
            ORDER BY e.created LIMIT 256""").fetchall()
        affected=[]
        for event,ident,deleted in rows:
            key=(ident,)
            candidate=receiver.execute('SELECT state,media_path FROM hybrid_candidates WHERE clip_id=?',key).fetchone()
            if (not CLIP_ID.fullmatch(ident) or
                not src.execute('SELECT 1 FROM cortalive_clip_tombstones WHERE clip_id=?',key).fetchone() or
                src.execute('SELECT 1 FROM clips WHERE id=?',key).fetchone() or
                src.execute('SELECT 1 FROM cortalive_managed_exports WHERE clip_id=?',key).fetchone() or
                q.execute("SELECT 1 FROM clips WHERE id=? AND state IS NOT 'DELETED'",key).fetchone() or
                receiver.execute('SELECT 1 FROM hybrid_uploads WHERE clip_id=?',key).fetchone() or
                receiver.execute('SELECT 1 FROM hybrid_upload_parts WHERE clip_id=?',key).fetchone() or
                (candidate and candidate[0]!='DELETED') or _remaining_media(s,ident,candidate[1] if candidate else None)):
                result['held']+=1
                continue
            result['ready']+=1
            if receiver.execute('SELECT 1 FROM hybrid_tombstones WHERE clip_id=?',key).fetchone():
                result['receiver_tombstone_present']+=1
            if apply:
                receiver.execute('INSERT OR IGNORE INTO hybrid_tombstones(clip_id,created) VALUES (?,?)',(ident,deleted))
                affected.append((event,ident))
        if apply:
            # The receiver protection is persisted first. If writing the
            # receipt fails, another pass safely reuses the existing tombstone.
            receiver.commit()
            for event,ident in affected:
                result['done']+=q.execute("""UPDATE hybrid_events SET state='DONE',stage='result',
                        updated=?,lease_until=0,last_error=''
                    WHERE event_id=? AND clip_id=? AND action='DELETE' AND state='PENDING' AND attempts=0""",
                    (time.time() if now is None else now,event,ident)).rowcount
            q.commit()
    return result
