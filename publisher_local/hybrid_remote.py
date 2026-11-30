"""VPS-owned storage for authenticated hybrid analysis proxies and tombstones."""
from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
import tempfile
import time
from pathlib import Path


class HybridRemoteStore:
    MAX_BYTES = 32 * 1024 * 1024

    def __init__(self, data_dir):
        self.data_dir = Path(data_dir).resolve()
        self.media_dir = self.data_dir / "hybrid-proxy"
        self.media_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.data_dir / "hybrid.sqlite3", timeout=8)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA busy_timeout=8000")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS hybrid_candidates(
                clip_id TEXT PRIMARY KEY,
                digest TEXT NOT NULL,
                revision INTEGER NOT NULL,
                metadata_json TEXT NOT NULL,
                media_path TEXT NOT NULL,
                state TEXT NOT NULL,
                created REAL NOT NULL,
                updated REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS hybrid_tombstones(
                clip_id TEXT PRIMARY KEY,
                created REAL NOT NULL
            );
        """)
        self.db.commit()

    def close(self):
        self.db.close()

    @staticmethod
    def _metadata(value):
        if not isinstance(value, dict):
            raise ValueError("Metadados inválidos")
        title = str(value.get("title", "")).strip()[:180]
        source = str(value.get("source_name", "")).strip()[:70]
        transcript = str(value.get("transcript", "")).strip()[:5000]
        try:
            score = float(value.get("score"))
            duration = float(value.get("duration"))
        except (TypeError, ValueError, OverflowError):
            raise ValueError("Pontuação ou duração inválida")
        if not math.isfinite(score) or not 0 <= score <= 100:
            raise ValueError("Pontuação inválida")
        if not math.isfinite(duration) or not 1 <= duration <= 600:
            raise ValueError("Duração inválida")
        source_digest=str(value.get("source_digest", ""))
        if source_digest and not re.fullmatch(r"[a-f0-9]{64}", source_digest):
            raise ValueError("Hash de origem inválido")
        source_job_id=str(value.get("source_job_id", ""))[:160]
        connection=str(value.get("sequence_connection", ""))[:100]
        sequence_start=value.get("sequence_start")
        if sequence_start is not None:
            try: sequence_start=float(sequence_start)
            except (TypeError,ValueError,OverflowError): raise ValueError("Início de sequência inválido")
            if not math.isfinite(sequence_start) or sequence_start < 0:
                raise ValueError("Início de sequência inválido")
        if connection and not re.fullmatch(r"[A-Za-z0-9_-]{1,100}",connection):
            raise ValueError("Conexão de sequência inválida")
        return {"title": title or "Trecho da live", "source_name": source,
                "transcript": transcript, "score": score, "duration": duration,
                "source_digest": source_digest, "source_job_id": source_job_id,
                "sequence_start": sequence_start, "sequence_connection": connection}

    def accept_candidate(self, clip_id, media, digest, revision, metadata, now=None):
        now = time.time() if now is None else float(now)
        if not re.fullmatch(r"[a-f0-9]{32}", str(clip_id or "")):
            raise ValueError("ID de clipe inválido")
        if type(revision) is not int or revision < 1:
            raise ValueError("Revisão inválida")
        if not isinstance(media, (bytes, bytearray)) or not 1 <= len(media) <= self.MAX_BYTES:
            raise ValueError("Proxy fora do limite")
        actual = hashlib.sha256(media).hexdigest()
        if not re.fullmatch(r"[a-f0-9]{64}", str(digest or "")) or actual != digest:
            raise ValueError("Hash do proxy não confere")
        clean = self._metadata(metadata)
        encoded = json.dumps(clean, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        with self.db:
            if self.db.execute("SELECT 1 FROM hybrid_tombstones WHERE clip_id=?", (clip_id,)).fetchone():
                return None
            old = self.db.execute("SELECT * FROM hybrid_candidates WHERE clip_id=?", (clip_id,)).fetchone()
            if old:
                if old["digest"] == digest and old["revision"] == revision:
                    return dict(old)
                if revision <= old["revision"]:
                    raise ValueError("Revisão obsoleta")
            path = self.media_dir / (clip_id + "-" + digest + ".mp4")
            if path.exists() and (path.is_symlink() or not path.is_file()):
                raise ValueError("Destino de proxy irregular")
            if not path.exists():
                with tempfile.NamedTemporaryFile(dir=self.media_dir, prefix="." + clip_id + "-", delete=False) as tmp:
                    temp = Path(tmp.name)
                    tmp.write(media)
                    tmp.flush()
                    __import__("os").fsync(tmp.fileno())
                temp.replace(path)
            if old:
                if Path(old["media_path"]).resolve() != path.resolve():
                    self._remove_managed(old["media_path"])
                self.db.execute("DELETE FROM hybrid_candidates WHERE clip_id=?", (clip_id,))
            self.db.execute(
                """INSERT INTO hybrid_candidates
                   (clip_id,digest,revision,metadata_json,media_path,state,created,updated)
                   VALUES(?,?,?,?,?,'PENDING',?,?)""",
                (clip_id, digest, revision, encoded, str(path), now, now),
            )
            return dict(self.db.execute("SELECT * FROM hybrid_candidates WHERE clip_id=?", (clip_id,)).fetchone())

    def get(self, clip_id):
        row = self.db.execute("SELECT * FROM hybrid_candidates WHERE clip_id=?", (clip_id,)).fetchone()
        if row:
            item = dict(row)
            item["metadata"] = json.loads(item.pop("metadata_json"))
            item["source_digest"] = item["metadata"].get("source_digest") or item["digest"]
            return item
        if self.db.execute("SELECT 1 FROM hybrid_tombstones WHERE clip_id=?", (clip_id,)).fetchone():
            return {"clip_id": clip_id, "state": "DELETED"}
        return None

    def _remove_managed(self, raw_path):
        path = Path(raw_path)
        if path.is_symlink():
            return
        try:
            resolved = path.resolve(strict=False)
            if resolved.parent == self.media_dir and resolved.name.endswith(".mp4"):
                resolved.unlink(missing_ok=True)
        except OSError:
            pass

    def tombstone(self, clip_id, now=None):
        now = time.time() if now is None else float(now)
        if not re.fullmatch(r"[a-f0-9]{32}", str(clip_id or "")):
            raise ValueError("ID de clipe inválido")
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO hybrid_tombstones(clip_id,created) VALUES(?,?)",
                            (clip_id, now))
            row = self.db.execute("SELECT media_path FROM hybrid_candidates WHERE clip_id=?", (clip_id,)).fetchone()
            if row:
                self._remove_managed(row["media_path"])
                self.db.execute("UPDATE hybrid_candidates SET state='DELETED',updated=? WHERE clip_id=?",
                                (now, clip_id))
        return True


def register_source_clip(data_dir, clip_id, candidate):
    """Register the proxy in the VPS source DB so its existing worker can analyze it."""
    data_dir = Path(data_dir).resolve()
    media_dir = data_dir / "clips"
    media_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    filename = "hybrid-" + clip_id + "-" + candidate["digest"][:12] + ".mp4"
    source = Path(candidate["media_path"])
    target = media_dir / filename
    if source.is_symlink() or not source.is_file():
        raise ValueError("Proxy gerenciado indisponível")
    metadata = candidate.get("metadata") or json.loads(candidate["metadata_json"])
    if target.exists() and (target.is_symlink() or hashlib.sha256(target.read_bytes()).hexdigest() != candidate["digest"]):
        raise ValueError("ID já usado por outra mídia")
    if not target.exists():
        with tempfile.NamedTemporaryFile(dir=media_dir, prefix="." + clip_id + "-", delete=False) as tmp:
            staged = Path(tmp.name)
            with source.open("rb") as src:
                while block := src.read(256 * 1024):
                    tmp.write(block)
            tmp.flush()
            __import__("os").fsync(tmp.fileno())
        staged.replace(target)
    conn = sqlite3.connect(data_dir / "next.sqlite3", timeout=8)
    try:
        conn.execute("PRAGMA busy_timeout=8000")
        conn.execute("BEGIN IMMEDIATE")
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"jobs", "clips"} <= tables:
            raise ValueError("Banco CortaLive indisponível")
        old = conn.execute("SELECT filename FROM clips WHERE id=?", (clip_id,)).fetchone()
        if old and not (old[0].startswith("hybrid-" + clip_id + "-") and old[0].endswith(".mp4")):
            raise ValueError("ID já pertence a um clipe independente")
        old_filename=old[0] if old else ""
        source_job_id=str(metadata.get("source_job_id", ""))
        job_key=hashlib.sha256(source_job_id.encode("utf-8")).hexdigest()[:32] if source_job_id else clip_id
        job_id = "hybrid" + job_key
        now = float(candidate["updated"])
        conn.execute("""INSERT OR IGNORE INTO jobs
          (id,url,platform,state,message,created,updated,segments,seconds,stop)
          VALUES(?,?,?,'DONE',?,?,?,0,?,1)""",
          (job_id, "https://hybrid.invalid/" + clip_id, "hybrid", "Análise híbrida",
           now, now, float(metadata["duration"])))
        cols = {r[1] for r in conn.execute("PRAGMA table_info(clips)")}
        values = {"id": clip_id, "job_id": job_id, "filename": filename,
                  "title": metadata["title"], "score": metadata["score"],
                  "duration": metadata["duration"], "created": now,
                  "transcript": metadata.get("transcript", ""),
                  "source_name": metadata.get("source_name", ""),
                  "source_platform": "hybrid",
                  "sequence_start": metadata.get("sequence_start"),
                  "sequence_connection": metadata.get("sequence_connection") or None}
        fields = [k for k in values if k in cols]
        if not {"id", "job_id", "filename", "title", "score", "duration", "created"} <= set(fields):
            raise ValueError("Esquema de clipes incompatível")
        if old:
            update_fields=[field for field in fields if field not in ("id","job_id")]
            conn.execute("UPDATE clips SET " + ",".join(field+"=?" for field in update_fields) + " WHERE id=?",
                         tuple(values[field] for field in update_fields)+(clip_id,))
        else:
            conn.execute("INSERT INTO clips (" + ",".join(fields) + ") VALUES (" +
                         ",".join("?" for _ in fields) + ")",
                         tuple(values[k] for k in fields))
        conn.commit()
        if old_filename and old_filename!=filename:
            previous=data_dir/"clips"/old_filename
            if not previous.is_symlink() and previous.resolve().parent==media_dir.resolve():
                previous.unlink(missing_ok=True)
        from publisher_local.queue_local import Queue, digest as file_digest
        import os
        publisher_home=Path(os.environ.get("CORTALIVE_PUBLISHER_HOME",str(data_dir/"publisher")))
        queue=Queue(publisher_home,data_dir)
        try:
            sha=file_digest(target)
            existing=queue.db.execute("SELECT id,digest FROM clips WHERE id=?",(clip_id,)).fetchone()
            if existing and existing["digest"]!=sha:
                raise ValueError("ID já existe com outra mídia na fila VPS")
            caption=metadata["title"]+(" — "+metadata["source_name"] if metadata.get("source_name") else "")
            if existing:
                has_submissions=queue.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='zernio_submissions'").fetchone()
                if has_submissions and queue.db.execute("SELECT 1 FROM zernio_submissions WHERE clip_id=?",(clip_id,)).fetchone():
                    raise ValueError("Clipe híbrido já foi submetido e não pode ser substituído")
                queue.db.execute("UPDATE clips SET filename=?,digest=?,score=?,duration=?,caption=?,created=?,state='REVIEW',source_name=? WHERE id=?",
                    (filename,sha,metadata["score"],metadata["duration"],caption,now,metadata.get("source_name", ""),clip_id))
                if queue.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='gemini_work'").fetchone():
                    queue.db.execute("UPDATE gemini_work SET state='CLEANUP',error_code='REMOTE_REVISION_CHANGED',result_json='' WHERE clip_id=? AND digest<>? AND remote_name<>''",(clip_id,sha))
                    queue.db.execute("DELETE FROM gemini_work WHERE clip_id=? AND digest<>? AND remote_name=''",(clip_id,sha))
                queue.db.commit()
            else:
                queue.db.execute("""INSERT OR IGNORE INTO clips
                    (id,filename,digest,score,duration,caption,created,state,source_name)
                    VALUES(?,?,?,?,?,?,?,'REVIEW',?)""",
                    (clip_id,filename,sha,metadata["score"],metadata["duration"],caption,now,metadata.get("source_name", "")))
                queue.db.commit()
                if not queue.db.execute("SELECT 1 FROM clips WHERE id=?",(clip_id,)).fetchone():
                    raise ValueError("Mídia duplicada em outro clipe VPS")
        finally:
            queue.db.close()
        return {"clip_id": clip_id, "filename": filename}
    except BaseException:
        conn.rollback()
        if not conn.execute("SELECT 1 FROM clips WHERE id=?", (clip_id,)).fetchone():
            target.unlink(missing_ok=True)
        raise
    finally:
        conn.close()


def remove_source_clip(data_dir, clip_id):
    """Remove only the worker-only row and media name generated for this hybrid ID."""
    data_dir = Path(data_dir).resolve()
    expected_prefix = "hybrid-" + clip_id + "-"
    conn = sqlite3.connect(data_dir / "next.sqlite3", timeout=8)
    try:
        with conn:
            row = conn.execute("SELECT filename FROM clips WHERE id=?", (clip_id,)).fetchone()
            if not row or not row[0].startswith(expected_prefix) or not row[0].endswith(".mp4"):
                return False
            conn.execute("DELETE FROM clips WHERE id=?", (clip_id,))
            conn.execute("DELETE FROM jobs WHERE id=?", ("hybrid" + clip_id,))
        target = data_dir / "clips" / row[0]
        if target.is_symlink():
            raise ValueError("Arquivo híbrido simbólico não pode ser removido")
        if target.resolve().parent == (data_dir / "clips").resolve():
            target.unlink(missing_ok=True)
        return True
    finally:
        conn.close()
