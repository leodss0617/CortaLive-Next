"""Ownership registry for gallery files copied by the Termux export watcher."""
from __future__ import annotations

import hashlib
import sqlite3
import time
from pathlib import Path


def ensure_schema(conn):
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS cortalive_managed_exports(
            clip_id TEXT PRIMARY KEY, path TEXT NOT NULL, digest TEXT NOT NULL,
            created REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS cortalive_clip_tombstones(
            clip_id TEXT PRIMARY KEY, deleted REAL NOT NULL);
    """)
    conn.commit()


def sha256(path):
    digest=hashlib.sha256()
    with Path(path).open('rb') as source:
        for block in iter(lambda:source.read(1024*1024),b''):
            digest.update(block)
    return digest.hexdigest()


def register_export(conn,clip_id,path,digest,now=None):
    path=Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError('Export managed inexistente ou simbólico')
    with conn:
        conn.execute("INSERT INTO cortalive_managed_exports(clip_id,path,digest,created) VALUES(?,?,?,?) "
                     "ON CONFLICT(clip_id) DO UPDATE SET path=excluded.path,digest=excluded.digest,created=excluded.created",
                     (clip_id,str(path.resolve()),str(digest),time.time() if now is None else float(now)))


def mark_deleted(conn,clip_id,now=None):
    with conn:
        conn.execute('INSERT OR IGNORE INTO cortalive_clip_tombstones(clip_id,deleted) VALUES(?,?)',
                     (clip_id,time.time() if now is None else float(now)))


def is_deleted(conn,clip_id):
    return bool(conn.execute('SELECT 1 FROM cortalive_clip_tombstones WHERE clip_id=?',(clip_id,)).fetchone())


def remove_export(conn,clip_id,export_root):
    row=conn.execute('SELECT path,digest FROM cortalive_managed_exports WHERE clip_id=?',(clip_id,)).fetchone()
    if not row:
        return None
    path=Path(row[0]);root=Path(export_root).resolve()
    try:
        if path.is_symlink() or not path.resolve(strict=False).is_relative_to(root):
            return False
        if path.exists():
            if not path.is_file() or sha256(path)!=row[1]:
                return False
            path.unlink()
        with conn:
            conn.execute('DELETE FROM cortalive_managed_exports WHERE clip_id=?',(clip_id,))
        return True
    except OSError:
        return False

def clip_deleted(data,clip_id):
    """Read the durable deletion marker without creating a database."""
    path=Path(data)/'next.sqlite3'
    if not path.is_file():return False
    with sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=8) as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='cortalive_clip_tombstones'").fetchone():return False
        return is_deleted(conn,clip_id)
