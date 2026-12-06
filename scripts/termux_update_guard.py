"""Fail-closed checks for the authenticated Termux update safety gate."""
import re
import sqlite3
import time
from pathlib import Path


def api_status_is_idle(payload):
    if not isinstance(payload, dict):
        return False

    base_keys = {
        "jobs", "clips", "marks", "channels", "engine_online",
        "channel_detection", "total_clips", "max_streams",
        "active_captures", "render",
    }
    allowed = (base_keys, base_keys | {"resource_mode"},
               base_keys | {"hybrid"}, base_keys | {"resource_mode", "hybrid"})
    if set(payload) not in allowed:
        return False
    if "resource_mode" in payload:
        mode = payload["resource_mode"]
        previous = {
            "enabled", "safe_optimization", "deferred_reason",
            "ram_total_kb", "ram_available_kb", "swap_total_kb", "swap_free_kb",
            "own_processes",
        }
        current = previous | {
            "pressure", "pswpin_pages", "pswpout_pages", "psi_some_avg10", "psi_full_avg10",
            "swap_in_pages_per_sec", "swap_out_pages_per_sec",
        }
        cgroup = current | {
            "cgroup_memory_limit_kb", "cgroup_memory_available_kb",
            "cgroup_swap_limit_kb", "cgroup_swap_free_kb",
        }
        if not isinstance(mode, dict) or set(mode) not in (previous, current, cgroup):
            return False
        if type(mode["enabled"]) is not bool or type(mode["safe_optimization"]) is not bool:
            return False
        if mode["deferred_reason"] is not None and type(mode["deferred_reason"]) is not str:
            return False
        if "pressure" in mode and mode["pressure"] not in ("normal", "high", "unavailable"):
            return False
        numeric = set(mode) - {"enabled", "safe_optimization", "pressure", "deferred_reason", "own_processes"}
        for key in numeric:
            value = mode[key]
            if value is not None and type(value) not in (int, float):
                return False
        own = mode["own_processes"]
        own_keys = {"process_count", "rss_kb", "pss_kb"}
        if set(mode) != previous:
            own_keys.add("swap_kb")
        if not isinstance(own, dict) or set(own) != own_keys:
            return False
        if type(own["process_count"]) is not int or own["process_count"] < 0:
            return False
        if any(value is not None and type(value) is not int for key, value in own.items() if key != "process_count"):
            return False

    if "hybrid" in payload:
        hybrid=payload["hybrid"]
        if not isinstance(hybrid,dict) or set(hybrid)!={"enabled","media_consent","sync"}:
            return False
        if type(hybrid["enabled"]) is not bool or type(hybrid["media_consent"]) is not bool:
            return False
        sync=hybrid["sync"]
        required_sync={"pending_analysis","pending_deletions","failed","counts"}
        if not isinstance(sync,dict) or not required_sync<=set(sync) or set(sync)-required_sync-{"recent","unavailable_analysis"}:
            return False
        counters={"pending_analysis","pending_deletions","failed"}
        if "unavailable_analysis" in sync:counters.add("unavailable_analysis")
        if any(type(sync[key]) is not int or sync[key]<0 for key in counters):
            return False
        if not isinstance(sync["counts"],dict):return False
        for key,value in sync["counts"].items():
            if (not isinstance(key,str) or not re.fullmatch(r"(?:ANALYZE|DELETE):(?:PENDING|RETRY|IN_FLIGHT|SENT|FAILED|DONE|CANCELLED|STALE|UNAVAILABLE)",key)
                    or type(value) is not int or value<0):return False
        if "recent" in sync:
            recent=sync["recent"]
            fields={"action","clip_id","state","stage","attempts","failure_attempts","polls","last_error","bytes_transferred","prep_ms","upload_ms","gemini_wait_ms","updated"}
            if not isinstance(recent,list) or len(recent)>12:return False
            for row in recent:
                if not isinstance(row,dict) or set(row)!=fields:return False
                if row["action"] not in ("ANALYZE","DELETE"):return False
                if not isinstance(row["clip_id"],str) or not re.fullmatch(r"[a-f0-9]{32}",row["clip_id"]):return False
                if row["state"] not in ("PENDING","RETRY","IN_FLIGHT","SENT","FAILED","DONE","CANCELLED","STALE","UNAVAILABLE"):return False
                if row["stage"] not in ("queued","preparing","uploading","received","gemini","result","fallback","error","awaiting_clip"):return False
                if any(type(row[key]) is not int or row[key]<0 for key in ("attempts","failure_attempts","polls")):return False
                if not isinstance(row["last_error"],str) or len(row["last_error"])>180:return False
                for key in ("bytes_transferred","prep_ms","upload_ms","gemini_wait_ms"):
                    if type(row[key]) is not int or row[key]<0:return False
                if type(row["updated"]) not in (int,float):return False

    jobs=payload.get("jobs")
    if not isinstance(jobs,list) or len(jobs)>100:
        return False
    active_states={"QUEUED","CONNECTING","CAPTURING","RECONNECTING","ANALYZING","RENDERING","PAUSING"}
    known_states=active_states|{"DONE","FAILED","STOPPED","PAUSED"}
    for job in jobs:
        if not isinstance(job,dict) or job.get("state") not in known_states or job["state"] in active_states:
            return False

    captures = payload.get("active_captures")
    if type(captures) is not int or captures < 0 or captures != 0:
        return False

    render = payload.get("render")
    if not isinstance(render, dict):
        return False
    fields={"current","queued","manual_queued","tasks"}
    if not fields<=set(render) or set(render)-fields-{"remote","last_result"}:
        return False
    if "last_result" in render and not isinstance(render["last_result"],dict):
        return False
    if "remote" in render and render["remote"]!={}:
        return False

    queued = render["queued"]
    manual_queued = render["manual_queued"]
    tasks = render["tasks"]
    if type(queued) is not int or type(manual_queued) is not int:
        return False
    if queued != 0 or manual_queued != 0 or not isinstance(tasks, list) or tasks:
        return False

    current = render["current"]
    if not isinstance(current, dict):
        return False
    if set(current) != {
        "kind", "task_id", "job_id", "progress", "note",
        "cancelable", "cancel_requested",
    }:
        return False

    return (
        current["kind"] is None
        and current["task_id"] is None
        and current["job_id"] is None
        and type(current["progress"]) is int
        and current["progress"] == 0
        and type(current["note"]) is str
        and current["note"] == ""
        and type(current["cancelable"]) is bool
        and current["cancelable"] is False
        and type(current["cancel_requested"]) is bool
        and current["cancel_requested"] is False
    )


def hybrid_queue_is_quiescent(path, now=None):
    """Allow durable pending work, but block a live hybrid operation lease."""
    path=Path(path)
    if not path.is_file():return True
    now=time.time() if now is None else float(now)
    try:
        with sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True,timeout=5) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='hybrid_events'").fetchone():return True
            columns={row[1] for row in db.execute("PRAGMA table_info(hybrid_events)")}
            if not {"state","lease_until"}<=columns:return False
            return not bool(db.execute("SELECT 1 FROM hybrid_events WHERE state='IN_FLIGHT' AND lease_until>? LIMIT 1",(now,)).fetchone())
    except (OSError,sqlite3.Error,ValueError,TypeError):
        return False
