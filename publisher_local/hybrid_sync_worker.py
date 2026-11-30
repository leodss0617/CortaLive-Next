"""Non-blocking Termux worker for durable hybrid uploads and analysis results."""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

from publisher_local.hybrid_client import (
    HybridClient, HybridTransportError, load_config,
)
from publisher_local.hybrid_sync import HybridOutbox
from publisher_local.queue_local import clip_path, digest

POLL_SECONDS = 30


def _proxy(q, event, source):
    directory = q.home / "hybrid-proxy"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = directory / (event["event_id"] + ".mp4")
    if target.is_symlink():
        raise ValueError("Proxy local simbólico")
    if target.is_file() and target.stat().st_size:
        return target
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise ValueError("FFmpeg indisponível para criar proxy")
    stage = directory / ("." + event["event_id"] + ".partial.mp4")
    try:
        from core.heavy_work import heavy_work_slot
        with heavy_work_slot(q.home / "heavy-work.lock", blocking=False):
            result = subprocess.run(
                [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                 "-i", str(source), "-vf",
                 "scale=640:640:force_original_aspect_ratio=decrease",
                 "-c:v", "libx264", "-preset", "ultrafast", "-crf", "32",
                 "-c:a", "aac", "-b:a", "48k", "-movflags", "+faststart", str(stage)],
                capture_output=True, timeout=180,
            )
            if result.returncode != 0 or not stage.is_file() or not stage.stat().st_size:
                stage.unlink(missing_ok=True)
                raise ValueError("Não foi possível gerar proxy audiovisual")
            if stage.stat().st_size > HybridClient.MAX_BYTES:
                stage.unlink(missing_ok=True)
                raise ValueError("Proxy audiovisual excede 32 MiB")
            os.chmod(stage, 0o600)
            os.replace(stage, target)
            return target
    finally:
        stage.unlink(missing_ok=True)


def _apply_result(q, event, analysis, now):
    current = q.db.execute(
        "SELECT * FROM clips WHERE id=? AND digest=? AND state IN ('REVIEW','READY')",
        (event["clip_id"], event["digest"]),
    ).fetchone()
    if not current:
        return False
    from publisher_local.gemini_worker import VERSION, init as init_gemini, _save
    init_gemini(q)
    _save(q, current, "DONE", now, result=json.dumps(
        analysis, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    return True


def sync_once(q, client=None, now=None):
    now = time.time() if now is None else float(now)
    config = load_config(q.home)
    outbox = HybridOutbox(q.home / "queue.sqlite3")
    try:
        if not config.get("endpoint") or not config.get("token"):
            return "HYBRID_DISABLED" if config.get("enabled") else "HYBRID_DELETE_CONFIG_REQUIRED"
        client = client or HybridClient(config["endpoint"], config["token"])
        sent = outbox.due_sent(limit=5, now=now) if config.get("enabled") else []
        for event in sent:
            if int(event["attempts"]) >= outbox.MAX_ATTEMPTS:
                outbox.fail(event["event_id"], "REMOTE_ANALYSIS_TIMEOUT", now)
                return "HYBRID_FALLBACK_LOCAL"
            if not outbox.mark_attempt(event["event_id"], now=now):
                continue
            try:
                answer = client.candidate_status(event["clip_id"])
                if (answer.get("clip_id") != event["clip_id"]
                        or answer.get("digest") != event["digest"]
                        or answer.get("revision") != event["revision"]):
                    outbox.fail(event["event_id"], "REMOTE_REVISION_MISMATCH", now)
                    return "HYBRID_FALLBACK_LOCAL"
                if answer.get("state") == "DELETED":
                    outbox.fail(event["event_id"], "REMOTE_TOMBSTONE", now)
                    return "HYBRID_DELETED"
                if answer.get("state") == "FAILED":
                    outbox.fail(event["event_id"], str(answer.get("error_code") or "REMOTE_ANALYSIS_FAILED"), now)
                    return "HYBRID_FALLBACK_LOCAL"
                analysis = answer.get("analysis")
                if answer.get("state") == "DONE" and isinstance(analysis, dict):
                    if outbox.complete_analysis(event["event_id"], event["digest"],
                                                event["revision"], analysis, now):
                        _apply_result(q, event, analysis, now)
                        (q.home / "hybrid-proxy" / (event["event_id"] + ".mp4")).unlink(missing_ok=True)
                        return "HYBRID_ANALYSIS_UPDATED"
                    return "HYBRID_RESULT_STALE"
                outbox.defer_sent(event["event_id"], now=now, poll_after=POLL_SECONDS)
                return "HYBRID_ANALYSIS_PENDING"
            except HybridTransportError as exc:
                outbox.retry(event["event_id"], now=now, error=exc.code)
                return "HYBRID_RETRY_QUEUED"
        pending = outbox.pending(limit=5, now=now)
        if not config.get("enabled"):
            pending = [event for event in pending if event["action"] == "DELETE"]
        for event in pending:
            if not outbox.mark_attempt(event["event_id"], now=now):
                continue
            try:
                if event["action"] == "DELETE":
                    client.delete_candidate(event["clip_id"])
                    outbox.complete_delete(event["event_id"], now)
                    return "HYBRID_DELETE_SYNCED"
                payload = json.loads(event["payload_json"])
                if payload.get("media_consent") is not True:
                    outbox.fail(event["event_id"], "MEDIA_CONSENT_REQUIRED", now)
                    return "HYBRID_CONSENT_REQUIRED"
                source = clip_path(q.source, payload.get("filename"))
                if digest(source) != event["digest"]:
                    outbox.fail(event["event_id"], "SOURCE_DIGEST_CHANGED", now)
                    return "HYBRID_FALLBACK_LOCAL"
                proxy = _proxy(q, event, source)
                answer = client.upload_candidate(
                    event["clip_id"], event["digest"], event["revision"], proxy, payload)
                if (answer.get("clip_id") != event["clip_id"]
                        or answer.get("digest") != event["digest"]
                        or answer.get("revision") != event["revision"]):
                    outbox.fail(event["event_id"], "REMOTE_REVISION_MISMATCH", now)
                    return "HYBRID_FALLBACK_LOCAL"
                outbox.mark_sent(event["event_id"], now=now, poll_after=POLL_SECONDS)
                return "HYBRID_UPLOAD_SENT"
            except HybridTransportError as exc:
                if not exc.retryable:
                    outbox.fail(event["event_id"], exc.code, now)
                    return "HYBRID_FALLBACK_LOCAL"
                outbox.retry(event["event_id"], now=now, error=exc.code)
                return "HYBRID_RETRY_QUEUED"
            except BlockingIOError:
                outbox.retry(event["event_id"], now=now, error="LOCAL_ENGINE_BUSY")
                return "HYBRID_WAIT_LOCAL_BUSY"
            except (OSError, ValueError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
                outbox.fail(event["event_id"], type(exc).__name__, now)
                return "HYBRID_FALLBACK_LOCAL"
        return "HYBRID_IDLE"
    finally:
        outbox.close()
