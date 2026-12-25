"""Bounded, read-only view of managed CortaLive storage and cleanup protections."""

import json
import os
import re
import shutil
import sqlite3
import stat
import time
from collections import Counter
from contextlib import closing
from pathlib import Path

ID = re.compile(r"[a-f0-9]{32}")
SEGMENT = re.compile(r"seg_\d+\.ts")
MEDIA = {".ts", ".mp4", ".mkv", ".m4v", ".webm", ".mov", ".mp3", ".aac", ".wav"}
SIDE_LIMIT = 900
BLOCK_AGE = 900
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
SAFE_FINISHED = {"STOPPED", "DONE"}
RECHECK = "Prévia apenas. O motor não apagou nenhum arquivo."
SOURCE_UNKNOWN = "Não foi possível confirmar todas as referências desta gravação."


class _Bounded:
    def __init__(self, max_entries, timeout):
        self.remaining = max_entries
        self.deadline = time.monotonic() + timeout
        self.complete = True

    def allow(self):
        return self.remaining > 0 and time.monotonic() < self.deadline

    def tick(self):
        if not self.allow():
            self.complete = False
            return False
        self.remaining -= 1
        return True


def _dirs(fd, budget):
    with os.scandir(fd) as children:
        for child in children:
            if not budget.tick():
                break
            try:
                st = child.stat(follow_symlinks=False)
            except OSError:
                budget.complete = False
                continue
            if stat.S_ISDIR(st.st_mode):
                yield child.name, st, True
            elif stat.S_ISREG(st.st_mode):
                yield child.name, st, False


def _metrics(fd, budget, accept, depth=1):
    n = size = reclaimable = 0
    for name, info, directory in _dirs(fd, budget):
        if directory and depth:
            try:
                inner = os.open(name, DIR_FLAGS, dir_fd=fd)
                try:
                    m, b, e = _metrics(inner, budget, accept, depth - 1)
                    n += m
                    size += b
                    reclaimable += e
                finally:
                    os.close(inner)
            except OSError:
                budget.complete = False
        elif not directory and accept(name):
            n += 1
            size += info.st_size
            if SEGMENT.fullmatch(name) and time.time() - info.st_mtime >= BLOCK_AGE:
                reclaimable += info.st_size
    return n, size, reclaimable


def _read_db(path, budget):
    if path.is_symlink() or not path.is_file():
        raise OSError("base indisponível")
    db = sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True, timeout=.18)
    db.set_progress_handler(lambda: not budget.allow(), 1200)
    db.row_factory = sqlite3.Row
    return db


def _source_jid(raw, data):
    if not isinstance(raw, str) or len(raw) > 4096:
        return None
    p = Path(raw)
    try:
        rel = p.relative_to(data / "sessions")
    except ValueError:
        return None
    if len(rel.parts) >= 2 and ID.fullmatch(rel.parts[0]) and ".." not in rel.parts:
        return rel.parts[0]
    return None


def _manifest_jids(raw, data):
    if not isinstance(raw, str) or len(raw) > 2 * 1024 * 1024:
        raise ValueError("manifesto excessivo")
    v = json.loads(raw)
    if not isinstance(v, dict):
        raise ValueError("manifesto inválido")
    return (
        {_source_jid(f["path"], data) for f in v.get("files", []) if isinstance(f, dict)} - {None}
    )


def _verified_original(raw, jid, data, budget):
    """Verify source identities without calling the engine's writable DB accessor."""
    saved = json.loads(raw)
    if saved.get("job_id") != jid or not ID.fullmatch(jid):
        return False
    files = saved.get("files")
    if not isinstance(files, list) or not 1 <= len(files) <= 300:
        return False
    if type(saved.get("offset")) not in (int, float) or not 0 <= saved["offset"] < 1e6:
        return False
    if type(saved.get("duration")) not in (int, float) or not 2 <= saved["duration"] <= 600:
        return False
    root = data / "sessions" / jid
    for item in files:
        if not budget.tick() or _source_jid(item.get("path"), data) != jid:
            return False
        relative = Path(item["path"]).relative_to(root)
        if not 1 <= len(relative.parts) <= 4:
            return False
        fd = None
        try:
            fd = os.open(root, DIR_FLAGS)
            for segment in relative.parts[:-1]:
                sub = os.open(segment, DIR_FLAGS, dir_fd=fd)
                os.close(fd)
                fd = sub
            st = os.stat(relative.name, dir_fd=fd, follow_symlinks=False)
            if (not stat.S_ISREG(st.st_mode) or st.st_size != item["size"]
                    or st.st_mtime_ns != item["mtime_ns"]):
                return False
        except OSError:
            return False
        finally:
            if fd is not None:
                os.close(fd)
    return True


def _label_map(db):
    sql = """SELECT job_id, max(channel_name) AS display_name FROM channel_streams GROUP BY job_id LIMIT ?"""
    try:
        return {r["job_id"]: str(r["display_name"] or "")[:72] for r in db.execute(sql, (SIDE_LIMIT + 1,))}
    except sqlite3.OperationalError:
        return {}


def _references(engine, data, budget):
    info = dict(
        clips=set(), edits=set(), jobs={}, queue=set(), original=Counter(),
        reedit=Counter(), outgoing=set(), confirmed=True,
    )
    with closing(_read_db(Path(engine.DB), budget)) as db:
        for sql, key in [
            ("SELECT filename FROM clips LIMIT ?", "clips"),
            ("SELECT id FROM clip_edits WHERE state='done' LIMIT ?", "edits"),
        ]:
            values = [r[0] for r in db.execute(sql, (SIDE_LIMIT + 1,))]
            if len(values) > SIDE_LIMIT:
                info["confirmed"] = False
            info[key].update(values[:SIDE_LIMIT])
        edited = [r[0] for r in db.execute(
            "SELECT DISTINCT job_id FROM clip_edits WHERE lower(state) IN ('pending','rendering') "
            "UNION SELECT DISTINCT job_id FROM marks WHERE lower(status) IN ('pending','rendering') LIMIT ?",
            (SIDE_LIMIT + 1,),
        )]
        if len(edited) > SIDE_LIMIT:
            info["confirmed"] = False
        info["queue"].update(edited)
        labels = _label_map(db)
        for row in db.execute("SELECT id,state,updated,platform FROM jobs LIMIT ?", (SIDE_LIMIT + 1,)):
            if len(info["jobs"]) >= SIDE_LIMIT:
                info["confirmed"] = False
                break
            jid = row["id"]
            info["jobs"][jid] = ({**dict(row), "label": labels.get(jid) or "Gravação"})
        for ix, row in enumerate(db.execute(
            "SELECT c.job_id,c.id,o.manifest FROM clip_originals o JOIN clips c ON c.id=o.clip_id LIMIT ?",
            (SIDE_LIMIT + 1,),
        )):
            if not budget.tick() or ix >= SIDE_LIMIT:
                info["confirmed"] = False
                break
            # Protect even a stale or unreadable manifest. A verified original
            # is only counted as available if all exact source identities match.
            info["original"][row["job_id"]] += 1
            try:
                for jid in _manifest_jids(row["manifest"], data) - {row["job_id"]}:
                    info["original"][jid] += 1
                if _verified_original(row["manifest"], row["job_id"], data, budget):
                    info["reedit"][row["job_id"]] += 1
            except Exception:
                info["confirmed"] = False
    try:
        from .render_queue_v28 import snapshot
        queue = snapshot()
        info["queue"].update(r["job_id"] for r in [queue["current"], queue["remote"], *queue["tasks"]] if r.get("job_id"))
    except Exception:
        info["confirmed"] = False
    publisher = Path(os.environ.get("CORTALIVE_PUBLISHER_HOME", Path.home() / ".cortalive-publisher-local")) / "queue.sqlite3"
    try:
        with closing(_read_db(publisher, budget)) as db:
            for ix, row in enumerate(db.execute(
                "SELECT source_manifest_json FROM hybrid_events "
                "WHERE state NOT IN ('DONE','CANCELLED','STALE','UNAVAILABLE') AND "
                "coalesce(source_manifest_json,'')<>'' LIMIT ?", (SIDE_LIMIT + 1,),
            )):
                if not budget.tick() or ix >= SIDE_LIMIT:
                    info["confirmed"] = False
                    break
                info["outgoing"].update(_manifest_jids(row[0], data))
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError):
        info["confirmed"] = False
    if (data / "remote-outgoing").exists():
        # Its journal can contain uncommitted multipart paths. Fail closed
        # rather than infer that the source is no longer being transferred.
        try:
            fd = os.open(data / "remote-outgoing", DIR_FLAGS)
            try:
                with os.scandir(fd) as stream:
                    if next(stream, None) is not None:
                        info["confirmed"] = False
            finally:
                os.close(fd)
        except OSError:
            info["confirmed"] = False
    info["complete"] = budget.complete and info["confirmed"]
    return info


def _has_sidecar(fd, name):
    try:
        os.stat(name, dir_fd=fd, follow_symlinks=False)
        return True
    except FileNotFoundError:
        return False
    except OSError:
        return True


def _metrics_for(data, folder, budget, accept, depth=1):
    try:
        fd = os.open(data / folder, DIR_FLAGS)
    except FileNotFoundError:
        return 0, 0, 0
    except OSError:
        budget.complete = False
        return 0, 0, 0
    try:
        return _metrics(fd, budget, accept, depth)
    finally:
        os.close(fd)


def storage_report(engine, *, max_entries=18000, timeout=1.6):
    """Return totals and conservative itemized cleanup preview. Never writes."""
    budget = _Bounded(max_entries, timeout)
    data = Path(engine.DATA).absolute()
    totals = dict(ready_bytes=0, ready_count=0, edits_bytes=0, edits_count=0,
                  raw_bytes=0, raw_count=0, remote_bytes=0, remote_count=0)
    try:
        info = _references(engine, data, budget)
    except (OSError, sqlite3.Error):
        info = dict(clips=set(), edits=set(), jobs={}, queue=set(), original=Counter(),
                    reedit=Counter(), outgoing=set(), confirmed=False, complete=False)
        budget.complete = False
    for folder, prefix in (("clips", "ready"), ("edits", "edits")):
        names = info[folder]
        n, b, _ = _metrics_for(
            data, folder, budget, lambda name, names=names, folder=folder:
                (name in names and Path(name).suffix.lower() == ".mp4") if folder == "clips"
                else (name.endswith(".mp4") and name[:-4] in names), 0,
        )
        totals[prefix + "_bytes"], totals[prefix + "_count"] = b, n
    is_media = lambda name: Path(name).suffix.lower() in MEDIA
    try:
        fd = os.open(data / "sessions", DIR_FLAGS)
    except FileNotFoundError:
        fd = None
    except OSError:
        fd = None
        budget.complete = False
    sessions = []
    if fd is not None:
        try:
            for jid, _, directory in _dirs(fd, budget):
                if not directory or not ID.fullmatch(jid):
                    continue
                try:
                    sub = os.open(jid, DIR_FLAGS, dir_fd=fd)
                    try:
                        n, b, eligible = _metrics(sub, budget, is_media, 2)
                        if not n:
                            continue
                        reasons = []
                        if _has_sidecar(sub, "render-backlog.json") or _has_sidecar(sub, "story-resume.json"):
                            reasons.append("Tem cortes ou uma sequência aguardando recuperação.")
                    finally:
                        os.close(sub)
                except OSError:
                    budget.complete = False
                    continue
                totals["raw_count"] += n
                totals["raw_bytes"] += b
                job = info["jobs"].get(jid, {})
                state = job.get("state", "DESCONHECIDO")
                if state not in SAFE_FINISHED:
                    reasons.append("A gravação não está confirmada como encerrada.")
                elif time.time() - (job.get("updated") or time.time()) < BLOCK_AGE:
                    reasons.append("A gravação terminou há pouco.")
                if jid in info["queue"]:
                    reasons.append("A gravação está na fila ou é usada por um corte em andamento.")
                if info["original"][jid]:
                    reasons.append("Um clipe depende desta gravação para ser reeditado.")
                if jid in info["outgoing"] or job.get("platform") == "hybrid":
                    reasons.append("Há dados ou transferências do motor híbrido associados.")
                if not info["confirmed"]:
                    reasons.append(SOURCE_UNKNOWN)
                if not reasons and not eligible:
                    reasons.append("Nenhum bloco antigo de captura foi confirmado.")
                sessions.append(dict(job_id=jid, label=job.get("label") or "Gravação",
                                     state=state, raw_count=n, raw_bytes=b,
                                     reedit_count=info["reedit"][jid], protected=bool(reasons),
                                     reasons=reasons, cleanup_candidate=not reasons,
                                     eligible_bytes=eligible if not reasons else 0,
                                     updated=job.get("updated") or 0))
        finally:
            os.close(fd)
    for folder in ("remote-renders", "remote-outgoing"):
        n, b, _ = _metrics_for(data, folder, budget, is_media, 3)
        totals["remote_count"] += n
        totals["remote_bytes"] += b
    try:
        d = shutil.disk_usage(data)
        disk = dict(total_bytes=d.total, free_bytes=d.free)
    except OSError:
        budget.complete = False
        disk = {"total_bytes": None, "free_bytes": None}
    if not budget.allow():
        budget.complete = False
    if not budget.complete:
        for row in sessions:
            if SOURCE_UNKNOWN not in row["reasons"]:
                row["reasons"].append(SOURCE_UNKNOWN)
            row.update(protected=True, cleanup_candidate=False, eligible_bytes=0)
    # Return a bounded response, preserving the overall measured totals.
    sessions.sort(key=lambda x: (-x["updated"], -x["raw_bytes"], x["job_id"]))
    eligible = [x for x in sessions if x["cleanup_candidate"]]
    sliced = sessions[:100]
    complete = budget.complete and info["complete"] and len(sliced) == len(sessions)
    return dict(totals=totals, disk=disk, sessions=sliced, complete=complete,
                warning=RECHECK if complete else "Consulta parcial ou com proteções ainda não confirmadas. " + RECHECK,
                cleanup=dict(eligible_bytes=sum(x["eligible_bytes"] for x in eligible),
                             eligible_count=len(eligible), automatic_changed=False))
