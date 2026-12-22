"""Non-blocking Termux worker for durable hybrid uploads and analysis results."""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import time
from pathlib import Path

from publisher_local.hybrid_client import (
    HybridClient, HybridTransportError, load_config,
)
from publisher_local.hybrid_sync import HybridOutbox
from publisher_local.queue_local import clip_path, digest

POLL_SECONDS = 30
REMOTE_ANALYSIS_TIMEOUT_SECONDS = 3 * 60 * 60


def _digest_sources(files):
    digest = hashlib.sha256()
    for source in files:
        with Path(source).open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
    return digest.hexdigest()


def enqueue_source_candidate(q, clip_id, files, offset, duration, payload, now=None):
    """Queue analysis from immutable closed capture segments before the edited MP4 exists."""
    config = load_config(q.home)
    if config.get("enabled") is not True or config.get("media_consent") is not True:
        return None
    base = (q.source / "sessions").resolve()
    stable = []
    for raw in files:
        path = Path(raw)
        if path.is_symlink() or not path.is_file():
            return None
        resolved = path.resolve(strict=True)
        if not resolved.is_relative_to(base):
            return None
        before = (resolved.stat().st_size, resolved.stat().st_mtime_ns)
        if before[0] <= 0:
            return None
        stable.append({"path": str(resolved), "size": before[0], "mtime_ns": before[1]})
    if not stable:
        return None
    media_digest = _digest_sources([item["path"] for item in stable])
    if any((Path(item["path"]).stat().st_size, Path(item["path"]).stat().st_mtime_ns)
           != (item["size"], item["mtime_ns"]) for item in stable):
        return None
    metadata = dict(payload)
    metadata["media_consent"] = True
    metadata["layout_source_version"] = 1
    manifest = {"files": stable, "offset": max(0.0, float(offset)),
                "duration": min(300.0, max(1.0, float(duration)))}
    outbox = HybridOutbox(q.home / "queue.sqlite3")
    try:
        return outbox.enqueue_candidate(clip_id, media_digest, metadata, now=now,
                                        source_manifest=manifest)
    finally:
        outbox.close()


def _proxy(q, event, source, source_manifest=None):
    if not re.fullmatch(r"[a-f0-9]{32}",str(event.get("event_id") or "")):
        raise ValueError("ID de evento híbrido inválido")
    directory = q.home / "hybrid-proxy"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if directory.is_symlink() or directory.resolve().parent!=q.home.resolve():
        raise ValueError("Diretório temporário híbrido irregular")
    os.chmod(directory,0o700)
    target = directory / (event["event_id"] + ".mp4")
    if target.is_symlink():
        raise ValueError("Proxy local simbólico")
    if target.is_file() and target.stat().st_size:
        return target
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise ValueError("FFmpeg indisponível para criar proxy")
    stage = directory / ("." + event["event_id"] + ".partial.mp4")
    concat = directory / ("." + event["event_id"] + ".concat.txt")
    try:
        command = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y"]
        if source_manifest:
            def escape(path):
                return str(Path(path).resolve()).replace("\\", "/").replace("'", "'\\''")
            concat.write_text("".join("file '" + escape(item["path"]) + "'\n"
                                        for item in source_manifest["files"]), encoding="utf-8")
            command += ["-f", "concat", "-safe", "0", "-i", str(concat),
                        "-ss", format(source_manifest['offset'],'.6f'), "-t", format(source_manifest['duration'],'.6f')]
        else:
            command += ["-i", str(source)]
        # Closed capture segments are already encoded. Remux only the selected
        # window; avoid spending Termux CPU on a second video encode.
        base_command=command+["-map","0:v:0","-map","0:a:0?"]
        # Raw-source layout timestamps require an exact window, not keyframe-only remux.
        compressed=["-vf","fps=8,scale=640:360:force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1",
                    "-c:v","libx264","-preset","ultrafast","-b:v","650k","-maxrate","800k","-bufsize","1200k","-threads","2",
                    "-c:a","aac","-b:a","64k","-ar","24000"]
        tail=["-avoid_negative_ts","make_zero","-movflags","+faststart",str(stage)]
        command=base_command+(compressed if source_manifest else ["-c","copy"])+tail
        from core.heavy_work import heavy_work_slot
        with heavy_work_slot(q.source / "heavy-work.lock", blocking=False):
            result = subprocess.run(command, capture_output=True, timeout=360)
            if not source_manifest and not result.returncode and stage.is_file() and stage.stat().st_size>HybridClient.MAX_BYTES:
                result=subprocess.run(base_command+compressed+tail,capture_output=True,timeout=360)
        if result.returncode != 0 or not stage.is_file() or not stage.stat().st_size:
            raise ValueError("Não foi possível gerar proxy audiovisual")
        if stage.stat().st_size > HybridClient.MAX_BYTES:
            raise ValueError("Proxy audiovisual excede 32 MiB")
        os.chmod(stage, 0o600)
        os.replace(stage, target)
        return target
    finally:
        stage.unlink(missing_ok=True)
        concat.unlink(missing_ok=True)


def _persist_gallery_title(q, clip, analysis):
    """Apply an accepted VPS title only to the same unchanged generic gallery clip."""
    clip=dict(clip)
    from publisher_local.gemini_worker import validated_render_title
    try:title=validated_render_title(analysis,clip.get("duration",0),clip.get("score",0))
    except (ValueError,TypeError,KeyError):return False
    from publisher_local.metadata import generic
    if generic(title,clip.get("source_name","")):
        return False
    try:
        path=clip_path(q.source,clip["filename"])
        if digest(path)!=clip["digest"]:return False
        database=q.source/"next.sqlite3"
        if database.is_symlink() or not database.is_file():return False
        with sqlite3.connect(database,timeout=5) as db:
            db.execute("PRAGMA busy_timeout=5000")
            columns={row[1] for row in db.execute("PRAGMA table_info(clips)")}
            if not {"id","filename","title","source_name"}<=columns:return False
            current=db.execute("SELECT filename,title,source_name FROM clips WHERE id=?",(clip["id"],)).fetchone()
            current_title=str(current[1] or "") if current else ""
            normalized_title=current_title.casefold().strip()
            auto_fallback=(normalized_title.endswith(" · momento marcado") or normalized_title.endswith(" · trecho da live"))
            if not current or current[0]!=clip["filename"] or not (generic(current_title,current[2]) or auto_fallback):return False
            changed=db.execute("UPDATE clips SET title=? WHERE id=? AND filename=?",(title,clip["id"],clip["filename"]))
            return changed.rowcount==1
    except (OSError,sqlite3.Error,ValueError,TypeError,KeyError):
        return False


def _apply_result(q, event, analysis, now):
    current = q.db.execute(
        "SELECT * FROM clips WHERE id=? AND state IN ('REVIEW','READY')",
        (event["clip_id"],),
    ).fetchone()
    active = q.db.execute("SELECT event_id,digest FROM hybrid_current WHERE clip_id=?",
                           (event["clip_id"],)).fetchone()
    if not active or active["event_id"] != event["event_id"] or active["digest"] != event["digest"]:
        return False
    if not current:
        return False
    from publisher_local.gemini_worker import VERSION, init as init_gemini, _save
    init_gemini(q)
    _save(q, current, "DONE", now, result=json.dumps(
        analysis, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    _persist_gallery_title(q,current,analysis)
    return True



def _fallback_source_to_final(q,outbox,event,payload,now):
    row=q.db.execute("SELECT * FROM clips WHERE id=? AND state IN ('REVIEW','READY')",
                     (event['clip_id'],)).fetchone()
    if not row:
        # A candidate whose source expired and whose final clip never materialized
        # must not occupy the queue forever. Retain the event for diagnostics.
        if now - float(event.get('created') or now) >= REMOTE_ANALYSIS_TIMEOUT_SECONDS:
            # Missing source is not a successful analysis. Preserve its
            # diagnostic record, but distinguish it from a service failure.
            with outbox.db:
                outbox.db.execute("UPDATE hybrid_events SET state='UNAVAILABLE',stage='error',last_error='FINAL_CLIP_UNAVAILABLE',updated=?,lease_until=0 WHERE event_id=? AND state='IN_FLIGHT'",(now,event['event_id']))
            return 'HYBRID_FALLBACK_LOCAL'
        outbox.defer_in_flight(event['event_id'],now=now,poll_after=POLL_SECONDS)
        return 'HYBRID_WAIT_FINAL_CLIP'
    try:
        final=clip_path(q.source,row['filename'])
        actual=digest(final)
    except (OSError,ValueError):
        outbox.defer_in_flight(event['event_id'],now=now,poll_after=POLL_SECONDS)
        return 'HYBRID_WAIT_FINAL_CLIP'
    if actual!=row['digest']:
        outbox.fail(event['event_id'],'FINAL_CLIP_DIGEST_CHANGED',now)
        return 'HYBRID_FALLBACK_LOCAL'
    final_payload=dict(payload)
    final_payload.update({'filename':row['filename'],'score':float(row['score']),
                          'duration':float(row['duration']),'capture_accepted':dict(row).get('capture_accepted')==1,'source_name':str(row['source_name'] or '')[:70]})
    outbox.enqueue_candidate(event['clip_id'],actual,final_payload,now=now)
    return 'HYBRID_SOURCE_FALLBACK_FINAL'


def retry_failed_analysis(q, outbox, clip_id, now=None):
    """Requeue a failed analysis only when the exact committed source is still available."""
    import json
    if not re.fullmatch(r"[a-f0-9]{32}",str(clip_id or "")):
        return 0
    row=outbox.db.execute("SELECT e.* FROM hybrid_current c JOIN hybrid_events e ON e.event_id=c.event_id WHERE c.clip_id=? AND e.action='ANALYZE' AND e.state='FAILED'",(clip_id,)).fetchone()
    if not row:return 0
    if row["source_manifest_json"]:
        try:manifest=json.loads(row["source_manifest_json"])
        except (ValueError,TypeError):return 0
        files=manifest.get("files") if isinstance(manifest,dict) else None
        if not isinstance(files,list) or not files:return 0
        base=(q.source/"sessions").resolve()
        stable=[]
        for item in files:
            try:path=Path(item["path"])
            except (KeyError,TypeError):return 0
            if path.is_symlink() or not path.is_file():return 0
            resolved=path.resolve(strict=True)
            if not resolved.is_relative_to(base):return 0
            stat=resolved.stat()
            if (stat.st_size,stat.st_mtime_ns)!=(item.get("size"),item.get("mtime_ns")):return 0
            stable.append(resolved)
        if _digest_sources(stable)!=row["digest"]:return 0
    else:
        try:
            payload=json.loads(row["payload_json"])
            path=clip_path(q.source,payload.get("filename"))
            if digest(path)!=row["digest"]:return 0
        except (ValueError,OSError,TypeError):return 0
    return outbox.retry_failed_analysis(clip_id,now=now)


def recover_failed(q,outbox,client,now):
    """Recover only current events with verified media; retain missing-media history."""
    rows=outbox.db.execute("""SELECT e.* FROM hybrid_current c JOIN hybrid_events e ON c.event_id=e.event_id
        WHERE e.action='ANALYZE' AND e.state IN ('FAILED','UNAVAILABLE')
        AND e.last_error IN ('FINAL_CLIP_UNAVAILABLE','REMOTE_ANALYSIS_TIMEOUT','REMOTE_SOURCE_UNAVAILABLE','REMOTE_UNAVAILABLE','HTTP_503','HTTP_502','HTTP_504','HTTP_429','HTTP_408')
        AND e.next_attempt<=? AND NOT EXISTS(SELECT 1 FROM hybrid_tombstones t WHERE t.clip_id=e.clip_id)
        ORDER BY e.next_attempt,e.created LIMIT 2""",(now,)).fetchall()
    for raw in rows:
        event=dict(raw); cid=event['clip_id']
        with outbox.db:
            outbox.db.execute("UPDATE hybrid_events SET next_attempt=? WHERE event_id=?",(now+900,event['event_id']))
        final=q.db.execute("SELECT * FROM clips WHERE id=? AND state IN ('REVIEW','READY')",(cid,)).fetchone()
        if final:
            try:
                path=clip_path(q.source,final['filename']); actual=digest(path)
                if actual!=final['digest']:continue
                payload=json.loads(event['payload_json'])
                payload.update(filename=final['filename'],duration=float(final['duration']),score=float(final['score']),capture_accepted=dict(final).get('capture_accepted')==1,source_name=str(final['source_name'] or '')[:70])
                outbox.enqueue_analysis(cid,actual,event['revision']+1,payload,now=now)
                continue
            except (OSError,ValueError,TypeError,KeyError):continue
        try:
            answer=client.candidate_status(cid)
        except HybridTransportError as exc:
            if exc.code!='HTTP_404':continue
            answer={}
        if (answer.get('clip_id')==cid and answer.get('digest')==event['digest'] and answer.get('revision')==event['revision'] and answer.get('state') in ('PENDING','ANALYZING','PROCESSING','DONE')):
            # Keep remote media and its exact identity, even if local segments expired.
            # Do not claim completion until a final clip exists.
            if event['last_error'] in ('REMOTE_ANALYSIS_TIMEOUT','REMOTE_UNAVAILABLE','HTTP_503','HTTP_502','HTTP_504','HTTP_429','HTTP_408') and event['state']=='FAILED':
                with outbox.db:
                    outbox.db.execute("UPDATE hybrid_events SET state='SENT',sent_at=?,next_attempt=?,lease_until=0,last_error='',stage='gemini',updated=? WHERE event_id=? AND state='FAILED'",(now,now+30,now,event['event_id']))
            continue
        try:
            manifest=json.loads(event['source_manifest_json'] or '{}')
            files=manifest.get('files',[])
            available=bool(files) and all(Path(f['path']).is_file() and not Path(f['path']).is_symlink() and Path(f['path']).resolve().is_relative_to((q.source/'sessions').resolve()) and (Path(f['path']).stat().st_size,Path(f['path']).stat().st_mtime_ns)==(f['size'],f['mtime_ns']) for f in files)
        except (OSError,ValueError,TypeError,KeyError):continue
        if available:
            if event['state']=='FAILED':retry_failed_analysis(q,outbox,cid,now)
        elif event['state']=='FAILED':
            with outbox.db:
                outbox.db.execute("UPDATE hybrid_events SET state='UNAVAILABLE',stage='error',updated=?,lease_until=0 WHERE event_id=? AND state='FAILED'",(now,event['event_id']))


def sync_once(q, client=None, now=None):
    now = time.time() if now is None else float(now)
    config = load_config(q.home)
    outbox = HybridOutbox(q.home / "queue.sqlite3")
    try:
        if not config.get("endpoint") or not config.get("token"):
            marker=Path(q.source)/"worker-only.enabled"
            if marker.is_file() and not marker.is_symlink() and not os.path.lexists(q.home/"hybrid.json"):
                from publisher_local.hybrid_receiver_receipts import reconcile
                if reconcile(q.home,q.source,apply=True,now=now)["done"]:
                    return "HYBRID_RECEIVER_DELETE_CONFIRMED"
            return "HYBRID_DISABLED" if config.get("enabled") else "HYBRID_DELETE_CONFIG_REQUIRED"
        client = client or HybridClient(config["endpoint"], config["token"])
        if config.get("enabled"):
            try:
                from publisher_local.performance import sync
                sync(q,client,now)
            except (OSError,ValueError,sqlite3.Error,HybridTransportError):pass

        with outbox.db:
            outbox.db.execute("""UPDATE hybrid_events
                SET state='RETRY',next_attempt=?,lease_until=0,failure_attempts=0,updated=?
                WHERE action='DELETE' AND state='FAILED' AND updated<=?
                  AND last_error IN ('HTTP_503','HTTP_502','HTTP_504','HTTP_429','HTTP_408','REMOTE_UNAVAILABLE')
                  AND EXISTS(SELECT 1 FROM hybrid_tombstones t WHERE t.event_id=hybrid_events.event_id)""",
                (now,now,now-900))

        if config.get("enabled") and config.get("media_consent"):
            recover_failed(q,outbox,client,now)
        sent = outbox.due_sent(limit=2, now=now) if config.get("enabled") else []
        for event in sent:
            sent_at=float(event.get("sent_at") or now)
            # Completed remote analysis is durable while local rendering is pending.
            # Do not query the remote API or reset its timeout indefinitely.
            if event.get("stage")=="awaiting_clip":
                cached=json.loads(event.get("result_json") or "{}")
                analysis=cached.get("_remote_completed")
                current=q.db.execute("SELECT 1 FROM clips WHERE id=? AND state IN ('REVIEW','READY')",(event["clip_id"],)).fetchone()
                if isinstance(analysis,dict) and current:
                    if outbox.mark_attempt(event["event_id"],now=now) and outbox.complete_analysis(event["event_id"],event["digest"],event["revision"],analysis,now):
                        _apply_result(q,event,analysis,now)
                        return "HYBRID_ANALYSIS_UPDATED"
                elif isinstance(analysis,dict):
                    with outbox.db:
                        outbox.db.execute("UPDATE hybrid_events SET next_attempt=? WHERE event_id=? AND state='SENT'",(now+300,event["event_id"]))
                continue
            if now-sent_at >= REMOTE_ANALYSIS_TIMEOUT_SECONDS:
                outbox.fail(event["event_id"], "REMOTE_ANALYSIS_TIMEOUT", now)
                continue
            if not outbox.mark_attempt(event["event_id"], now=now):
                continue
            try:
                outbox.update_progress(event["event_id"], "gemini", now=now)
                answer = client.candidate_status(event["clip_id"])
                if (answer.get("clip_id") != event["clip_id"]
                        or answer.get("digest") != event["digest"]
                        or answer.get("revision") != event["revision"]):
                    outbox.fail(event["event_id"], "REMOTE_REVISION_MISMATCH", now)
                    continue
                if answer.get("state") == "DELETED":
                    outbox.fail(event["event_id"], "REMOTE_TOMBSTONE", now)
                    continue
                if answer.get("state") == "FAILED":
                    outbox.fail(event["event_id"], str(answer.get("error_code") or "REMOTE_ANALYSIS_FAILED"), now)
                    continue
                analysis = answer.get("analysis")
                early=answer.get("layout_scenes")
                if early is None and isinstance(analysis,dict):early=analysis.get("layout_scenes")
                if event.get("source_manifest_json") and early:
                    from core.dynamic_layout import validate_context
                    plan=validate_context(early,json.loads(event["source_manifest_json"])["duration"])
                    if plan:
                        with outbox.db:
                            outbox.db.execute("UPDATE hybrid_events SET result_json=? WHERE event_id=? AND state='IN_FLIGHT' AND EXISTS(SELECT 1 FROM hybrid_current WHERE event_id=?) AND NOT EXISTS(SELECT 1 FROM hybrid_tombstones WHERE clip_id=?)",
                                (json.dumps({"layout_scenes":plan},ensure_ascii=False),event["event_id"],event["event_id"],event["clip_id"]))
                if answer.get("state") == "DONE" and isinstance(analysis, dict):
                    current = q.db.execute("SELECT 1 FROM clips WHERE id=? AND state IN ('REVIEW','READY')",
                                           (event["clip_id"],)).fetchone()
                    if not current:
                        manifest=json.loads(event.get("source_manifest_json") or "{}")
                        files=manifest.get("files",[])
                        expired=bool(files) and not all(Path(f["path"]).is_file() for f in files) and now-float(event.get("created") or now)>REMOTE_ANALYSIS_TIMEOUT_SECONDS
                        cache=dict(analysis)
                        cache["_remote_completed"]=analysis
                        if early:cache["layout_scenes"]=early
                        with outbox.db:
                            outbox.db.execute("""UPDATE hybrid_events SET state=?,stage=?,result_json=?,next_attempt=?,updated=?,lease_until=0,last_error=? WHERE event_id=? AND state='IN_FLIGHT' AND EXISTS(SELECT 1 FROM hybrid_current WHERE event_id=?) AND NOT EXISTS(SELECT 1 FROM hybrid_tombstones WHERE clip_id=?)""",
                                ("UNAVAILABLE" if expired else "SENT","error" if expired else "awaiting_clip",json.dumps(cache,ensure_ascii=False),now+300,now,"SOURCE_EXPIRED_RESULT_SAVED" if expired else "",event["event_id"],event["event_id"],event["clip_id"]))
                        continue
                    outbox.update_progress(event["event_id"], "gemini", duration_ms=max(0,int((now-float(event.get("sent_at") or now))*1000)), now=now)
                    if outbox.complete_analysis(event["event_id"], event["digest"],
                                                event["revision"], analysis, now):
                        _apply_result(q, event, analysis, now)
                        (q.home / "hybrid-proxy" / (event["event_id"] + ".mp4")).unlink(missing_ok=True)
                        return "HYBRID_ANALYSIS_UPDATED"
                    return "HYBRID_RESULT_STALE"
                outbox.defer_sent(event["event_id"], now=now, poll_after=POLL_SECONDS)
                continue
            except HybridTransportError as exc:
                outbox.retry(event["event_id"], now=now, error=exc.code)
                continue
        pending = outbox.pending(limit=5, now=now)
        if not config.get("enabled"):
            pending = [event for event in pending if event["action"] == "DELETE"]
        for event in pending:
            if not outbox.mark_attempt(event["event_id"], now=now):
                continue
            prep_started=None
            try:
                if event["action"] == "DELETE":
                    answer=client.delete_candidate(event["clip_id"])
                    if not isinstance(answer,dict) or answer.get("state")!="DELETED" or answer.get("clip_id")!=event["clip_id"]:
                        raise ValueError("Confirmação de exclusão inválida")
                    outbox.complete_delete(event["event_id"], now)
                    return "HYBRID_DELETE_SYNCED"
                if event.get("manual_retry") and float(event.get("sent_at") or 0)>0:
                    answer=client.retry_candidate(event["clip_id"],event["digest"],event["revision"])
                    if answer is not None:
                        if (answer.get("clip_id")!=event["clip_id"] or answer.get("digest")!=event["digest"]
                                or answer.get("revision")!=event["revision"]):
                            outbox.fail(event["event_id"],"REMOTE_REVISION_MISMATCH",now)
                            return "HYBRID_FALLBACK_LOCAL"
                        if answer.get("state")=="UNAVAILABLE":
                            outbox.fail(event["event_id"],"REMOTE_SOURCE_UNAVAILABLE",now)
                            return "HYBRID_FALLBACK_LOCAL"
                        outbox.mark_sent(event["event_id"],now=now,poll_after=POLL_SECONDS)
                        return "HYBRID_ANALYSIS_RETRIED"
                payload = json.loads(event["payload_json"])
                if payload.get("media_consent") is not True:
                    outbox.fail(event["event_id"], "MEDIA_CONSENT_REQUIRED", now)
                    return "HYBRID_CONSENT_REQUIRED"
                manifest = {}
                if event.get("source_manifest_json"):
                    try: manifest = json.loads(event["source_manifest_json"])
                    except (TypeError, json.JSONDecodeError): manifest = {}
                if isinstance(manifest, dict) and manifest.get("files"):
                    files=[]
                    base=(q.source/"sessions").resolve()
                    for item in manifest["files"]:
                        path=Path(item.get("path", ""))
                        if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(base):
                            return _fallback_source_to_final(q,outbox,event,payload,now)
                        stat=path.stat()
                        if (stat.st_size,stat.st_mtime_ns)!=(item.get("size"),item.get("mtime_ns")):
                            return _fallback_source_to_final(q,outbox,event,payload,now)
                        files.append(path.resolve())
                    if _digest_sources(files)!=event["digest"]:
                        return _fallback_source_to_final(q,outbox,event,payload,now)
                    source=None
                else:
                    source = clip_path(q.source, payload.get("filename"))
                    if digest(source) != event["digest"]:
                        outbox.fail(event["event_id"], "SOURCE_DIGEST_CHANGED", now)
                        return "HYBRID_FALLBACK_LOCAL"
                    files=None
                outbox.update_progress(event["event_id"], "preparing", now=now)
                prep_started=time.monotonic()
                proxy = _proxy(q, event, source, manifest if files else None)
                outbox.update_progress(event["event_id"], "preparing", duration_ms=int((time.monotonic()-prep_started)*1000), now=now)
                outbox.update_progress(event["event_id"], "uploading", 0, now=now)
                upload_started=time.monotonic()
                answer = client.upload_candidate(
                    event["clip_id"], event["digest"], event["revision"], proxy, payload,
                    progress=lambda sent,total:outbox.update_progress(event["event_id"],"uploading",sent,now=now))
                if (answer.get("clip_id") != event["clip_id"]
                        or answer.get("digest") != event["digest"]
                        or answer.get("revision") != event["revision"]):
                    outbox.fail(event["event_id"], "REMOTE_REVISION_MISMATCH", now)
                    return "HYBRID_FALLBACK_LOCAL"
                outbox.update_progress(event["event_id"], "received", int(proxy.stat().st_size), duration_ms=int((time.monotonic()-upload_started)*1000), now=now)
                outbox.mark_sent(event["event_id"], now=now, poll_after=POLL_SECONDS)
                proxy.unlink(missing_ok=True)
                return "HYBRID_UPLOAD_SENT"
            except subprocess.TimeoutExpired:
                if prep_started is not None:
                    outbox.update_progress(event["event_id"],"preparing",duration_ms=int((time.monotonic()-prep_started)*1000),now=now)
                outbox.retry(event["event_id"], now=now, error="PREPARE_TIMEOUT")
                return "HYBRID_RETRY_QUEUED"
            except HybridTransportError as exc:
                if not exc.retryable:
                    outbox.fail(event["event_id"], exc.code, now)
                    return "HYBRID_FALLBACK_LOCAL"
                outbox.retry(event["event_id"], now=now, error=exc.code)
                return "HYBRID_RETRY_QUEUED"
            except BlockingIOError:
                outbox.defer_in_flight(event["event_id"], now=now, poll_after=POLL_SECONDS)
                return "HYBRID_WAIT_LOCAL_BUSY"
            except (OSError, ValueError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
                outbox.fail(event["event_id"], type(exc).__name__, now)
                return "HYBRID_FALLBACK_LOCAL"
        return "HYBRID_IDLE"
    finally:
        outbox.close()
