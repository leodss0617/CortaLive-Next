"""Bounded two-hour retention pass for quiescent captures, inside the engine.

This is not the manual cleanup path. It only uses existing proof-backed
retirement. Locks and the existing per-source retirement receipts still
decide whether a file can be removed. The cursor is a scheduling hint only.
"""
from __future__ import annotations

from contextlib import closing
from pathlib import Path
import json
import os
import sqlite3
import tempfile
import time

from . import block_retention as br

INTERVAL_SECONDS=2*60*60
STARTUP_GRACE=45
RETRY_SECONDS=30
MAX_JOBS=32
MAX_BATCHES_PER_JOB=8
MAX_SWEEP_SECONDS=60
CURSOR_NAME='periodic-retention-v1.json'


def _load_cursor(path):
    try:
        if path.is_symlink() or path.stat().st_size>4096:return ''
        item=br._read_json(path)
        cursor=item.get('cursor') if isinstance(item,dict) and item.get('version')==1 else None
        return cursor if isinstance(cursor,str) and br.ID.fullmatch(cursor) else ''
    except (OSError,ValueError):
        return ''


def _save_checkpoint(path,cursor,sessions,removed,freed):
    checked_at=int(time.time())
    value={'version':1,'cursor':cursor,'checked_at':checked_at,'next_run_at':checked_at+INTERVAL_SECONDS,
           'sessions_scanned':sessions,'removed_segments':removed,'freed_bytes':freed}
    with tempfile.NamedTemporaryFile(dir=path.parent,prefix='.periodic-retention-',delete=False) as out:
        tmp=Path(out.name)
        try:
            out.write(json.dumps(value,separators=(',',':')).encode())
            out.flush()
            os.fsync(out.fileno())
            os.replace(tmp,path)
        finally:
            tmp.unlink(missing_ok=True)


def run_sweep(engine):
    """Return metrics, or None if maintenance/busy state warrants deferring."""
    from . import manual_block_cleanup as manual,render_queue_v28 as queue
    if manual.active() or queue._maintenance:return None
    data=Path(engine.DATA).absolute()
    checkpoint=data/CURSOR_NAME
    cursor=_load_cursor(checkpoint)
    deadline=time.monotonic()+MAX_SWEEP_SECONDS
    try:
        with closing(br._db(Path(engine.DB))) as db:
            def select(after):
                return db.execute("""
                    SELECT id FROM jobs
                    WHERE state IN ('PAUSED','DONE','STOPPED') AND platform<>'hybrid' AND id>?
                    AND length(id)=32 AND id NOT GLOB '*[^a-f0-9]*'
                    ORDER BY id ASC LIMIT ?
                """,(after,MAX_JOBS+1)).fetchall()
            rows=select(cursor)
            if not rows and cursor:
                rows=select('')
                cursor=''
    except (OSError,ValueError,sqlite3.Error):
        return None
    sessions=removed=freed=visited=0
    for row in rows[:MAX_JOBS]:
        jid=row['id']
        if time.monotonic()>=deadline or manual.active() or queue._maintenance:break
        if not isinstance(jid,str) or not br.ID.fullmatch(jid):
            # Corrupt rows do not supply delete paths or prevent scanning valid IDs.
            visited+=1
            continue
        folder=data/'sessions'/jid
        try:
            ledger=br._read_json(folder/'capture-timeline.json') if not folder.is_symlink() else None
            if not isinstance(ledger,list):continue
            sessions+=1
            for _ in range(MAX_BATCHES_PER_JOB):
                if time.monotonic()>=deadline or manual.active() or queue._maintenance:break
                count,size=br.prune_closed_blocks(engine,jid,folder,ledger,sweep_only=True)
                removed+=count
                freed+=size
                if count<br.MAX_FILES:break
                time.sleep(.025) # Yield between short guarded retirement batches.
        except (OSError,ValueError):
            pass
        finally:
            cursor=jid
            visited+=1
    if not visited and rows:return None
    if visited==len(rows):cursor=''
    try:_save_checkpoint(checkpoint,cursor,sessions,removed,freed)
    except OSError:print('CORTALIVE_PERIODIC_RETENTION_CHECKPOINT_ERROR',flush=True)
    return sessions,removed,freed,cursor


def run_forever(engine,*,sleep=time.sleep):
    """Daemon entry point; keep checking even if a single invocation fails."""
    sleep(STARTUP_GRACE)
    while True:
        try:
            result=run_sweep(engine)
            if result is not None:
                sessions,removed,freed,_=result
                print(f'CORTALIVE_PERIODIC_RETENTION sessions={sessions} removed={removed} bytes={freed}',flush=True)
        except Exception:
            print('CORTALIVE_PERIODIC_RETENTION_DEFERRED',flush=True)
            result=None
        sleep(RETRY_SECONDS if result is None else INTERVAL_SECONDS)

