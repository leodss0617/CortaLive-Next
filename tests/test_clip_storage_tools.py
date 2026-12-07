import json
import os
import sqlite3
import time
from types import SimpleNamespace

from core import clip_storage_tools, render_queue_v28


def _sample(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    for name in ("clips", "edits", "sessions"):
        (data / name).mkdir()
    pub = tmp_path / "publisher"
    pub.mkdir()
    with sqlite3.connect(pub / "queue.sqlite3") as db:
        db.execute("CREATE TABLE hybrid_events(state TEXT,source_manifest_json TEXT)")
    monkeypatch.setenv("CORTALIVE_PUBLISHER_HOME", str(pub))
    monkeypatch.setattr(render_queue_v28, "snapshot", lambda: {"current": {}, "remote": {}, "tasks": []})
    with sqlite3.connect(data / "next.sqlite3") as db:
        db.executescript("""
CREATE TABLE clips(id TEXT,job_id TEXT,filename TEXT);
CREATE TABLE clip_originals(clip_id TEXT,manifest TEXT);
CREATE TABLE clip_edits(id TEXT,job_id TEXT,state TEXT);
CREATE TABLE jobs(id TEXT,state TEXT,updated REAL,platform TEXT);
CREATE TABLE channel_streams(job_id TEXT,channel_name TEXT);
CREATE TABLE marks(job_id TEXT,status TEXT);
""")
    return SimpleNamespace(DATA=data, DB=data / "next.sqlite3"), pub


def _job(engine, jid, state="DONE", name="Streamer", age=1200):
    now = time.time()
    with sqlite3.connect(engine.DB) as db:
        db.execute("INSERT INTO jobs VALUES(?,?,?,'kick')", (jid, state, now - age))
        db.execute("INSERT INTO channel_streams VALUES(?,?)", (jid, name))
    folder = engine.DATA / "sessions" / jid / "connection_01"
    folder.mkdir(parents=True)
    raw = folder / "seg_000001.ts"
    raw.write_bytes(b"12345678")
    os.utime(raw, (now - age, now - age))
    return raw


def test_totals_and_reedit_protection_do_not_write_files(tmp_path, monkeypatch):
    eng, _ = _sample(tmp_path, monkeypatch)
    raw = _job(eng, "a"*32)
    idle = _job(eng, "b"*32)
    ready = "c"*32 + ".mp4"
    alternative = "d"*32
    (eng.DATA / "clips" / ready).write_bytes(b"ready")
    (eng.DATA / "edits" / (alternative + ".mp4")).write_bytes(b"alt")
    st = raw.stat()
    with sqlite3.connect(eng.DB) as db:
        db.execute("INSERT INTO clips VALUES(?,?,?)", (ready[:-4], "a"*32, ready))
        db.execute("INSERT INTO clip_edits VALUES(?,?,'done')", (alternative, "a"*32))
        db.execute("INSERT INTO clip_originals VALUES(?,?)", (ready[:-4], json.dumps({
            "job_id": "a"*32, "offset": 0.5, "duration": 10,
            "files": [{"path": str(raw), "size": st.st_size, "mtime_ns": st.st_mtime_ns}],
        })))
    imprint = eng.DB.read_bytes()
    report = clip_storage_tools.storage_report(eng)
    assert report["totals"] == {"ready_bytes":5,"ready_count":1, "edits_bytes":3,"edits_count":1,
                               "raw_bytes":16,"raw_count":2, "remote_bytes":0,"remote_count":0}
    A, B = (next(x for x in report["sessions"] if x["job_id"]==jid) for jid in ("a"*32,"b"*32))
    assert A["protected"] and A["reedit_count"] == 1
    assert B["cleanup_candidate"] and B["eligible_bytes"] == 8
    assert report["cleanup"]["eligible_count"] == 1
    assert raw.read_bytes()==idle.read_bytes()==b"12345678"
    assert eng.DB.read_bytes()==imprint


def test_queue_and_hybrid_and_failed_scan_close_protection(tmp_path, monkeypatch):
    eng,pub = _sample(tmp_path, monkeypatch)
    aid = "a"*32
    bid = "b"*32
    cid = "c"*32
    _job(eng, aid)
    attached = _job(eng, bid)
    _job(eng, cid, state="CAPTURING", age=0)
    monkeypatch.setattr(render_queue_v28, "snapshot", lambda: {
        "current": {}, "remote": {}, "tasks": [{"job_id": aid}]})
    with sqlite3.connect(pub / "queue.sqlite3") as db:
        db.execute("INSERT INTO hybrid_events VALUES('PENDING',?)",
                   (json.dumps({"files": [{"path": str(attached)}]}),))
    report = clip_storage_tools.storage_report(eng)
    assert len(report["sessions"]) == 3
    assert all(row["protected"] for row in report["sessions"])
    assert report["cleanup"]["eligible_count"] == 0
    limited = clip_storage_tools.storage_report(eng, max_entries=2)
    assert limited["complete"] is False and limited["cleanup"]["eligible_count"] == 0


def test_does_not_follow_symlink_or_count_unknown_clip(tmp_path, monkeypatch):
    eng,_ = _sample(tmp_path, monkeypatch)
    raw = _job(eng, "a"*32)
    external = tmp_path / "outside.mp4"
    external.write_bytes(b"secret"*10)
    (eng.DATA / "clips" / "linked.mp4").symlink_to(external)
    (raw.parent / "seg_000002.ts").symlink_to(external)
    (raw.parent / "dangling.mp4").write_bytes(b"ordinary")
    (eng.DATA / "clips" / "unregistered.mp4").write_bytes(b"none")
    with sqlite3.connect(eng.DB) as db:
        db.execute("INSERT INTO clips VALUES('linked',?,'linked.mp4')", ("a"*32,))
    report = clip_storage_tools.storage_report(eng)
    assert report["totals"]["ready_count"] == 0
    assert report["totals"]["raw_bytes"] == len(b"12345678ordinary")
    assert external.read_bytes() == b"secret"*10
