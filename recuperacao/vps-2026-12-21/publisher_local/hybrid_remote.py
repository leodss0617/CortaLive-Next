"""VPS-owned storage for authenticated hybrid analysis proxies and tombstones."""
from __future__ import annotations

import hashlib
import json
import math
import re
import shutil
import sqlite3
import tempfile
import time
from pathlib import Path


class HybridRemoteStore:
    MAX_BYTES = 32 * 1024 * 1024
    PART_BYTES = 4 * 1024 * 1024
    MAX_STAGING_BYTES = 64 * 1024 * 1024
    MAX_MANAGED_BYTES = 1024 * 1024 * 1024
    MAX_ACTIVE_UPLOADS = 1
    UPLOAD_TTL_SECONDS = 24 * 60 * 60
    MIN_FREE_BYTES = 512 * 1024 * 1024

    def __init__(self, data_dir):
        import os
        self.data_dir = Path(data_dir).resolve()
        self.media_dir = self.data_dir / "hybrid-proxy"
        self.media_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.media_dir.is_symlink():
            raise ValueError("Diretório de mídia simbólico")
        self.incoming_dir = self.media_dir / "incoming"
        self.incoming_dir.mkdir(mode=0o700, exist_ok=True)
        if self.incoming_dir.is_symlink():raise ValueError("Diretório temporário simbólico")
        os.chmod(self.media_dir,0o700);os.chmod(self.incoming_dir,0o700)
        self.db = sqlite3.connect(self.data_dir / "hybrid.sqlite3", timeout=8)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA busy_timeout=8000")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS hybrid_candidates(
                clip_id TEXT PRIMARY KEY, digest TEXT NOT NULL, revision INTEGER NOT NULL,
                metadata_json TEXT NOT NULL, media_path TEXT NOT NULL, state TEXT NOT NULL,
                created REAL NOT NULL, updated REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS hybrid_tombstones(clip_id TEXT PRIMARY KEY, created REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS hybrid_uploads(
                clip_id TEXT PRIMARY KEY, source_digest TEXT NOT NULL, revision INTEGER NOT NULL,
                part_count INTEGER NOT NULL, total_size INTEGER NOT NULL, updated REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS hybrid_upload_parts(
                clip_id TEXT NOT NULL, part_index INTEGER NOT NULL, part_digest TEXT NOT NULL,
                size INTEGER NOT NULL, PRIMARY KEY(clip_id,part_index));
        """)
        self.db.commit()
        self._cleanup_expired_uploads()

    def close(self):
        self.db.close()

    @staticmethod
    def _metadata(value):
        if not isinstance(value, dict):
            raise ValueError("Metadados inválidos")
        title = str(value.get("title", "")).strip()[:180]
        source = str(value.get("source_name", "")).strip()[:70]
        platform = str(value.get("source_platform", "")).strip().lower()
        if platform not in ("", "kick", "twitch", "youtube", "tiktok"):
            raise ValueError("Plataforma de origem inválida")
        transcript = str(value.get("transcript", "")).strip()[:5000]
        try:
            score = float(value.get("score")); duration = float(value.get("duration"))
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
                "source_platform": platform, "transcript": transcript, "score": score, "duration": duration,
                "source_digest": source_digest, "source_job_id": source_job_id,
                "sequence_start": sequence_start, "sequence_connection": connection,
                "capture_accepted": value.get("capture_accepted") is True}

    @staticmethod
    def _valid_identity(clip_id, source_digest, revision):
        if not re.fullmatch(r"[a-f0-9]{32}", str(clip_id or "")):
            raise ValueError("ID de clipe inválido")
        if not re.fullmatch(r"[a-f0-9]{64}", str(source_digest or "")):
            raise ValueError("Hash de origem inválido")
        if type(revision) is not int or revision < 1:
            raise ValueError("Revisão inválida")

    def _upload_dir(self, clip_id, source_digest, revision):
        self._valid_identity(clip_id, source_digest, revision)
        return self.incoming_dir / f"{clip_id}-{source_digest}-{revision}"

    def _cleanup_expired_uploads(self, now=None):
        now=time.time() if now is None else float(now)
        stale=self.db.execute("SELECT clip_id,source_digest,revision FROM hybrid_uploads WHERE updated<?",
                              (now-self.UPLOAD_TTL_SECONDS,)).fetchall()
        for row in stale:
            directory=self._upload_dir(row["clip_id"],row["source_digest"],row["revision"])
            if not directory.is_symlink():
                shutil.rmtree(directory,ignore_errors=True)
        if stale:
            with self.db:
                self.db.execute("DELETE FROM hybrid_upload_parts WHERE clip_id IN (SELECT clip_id FROM hybrid_uploads WHERE updated<?)",
                                (now-self.UPLOAD_TTL_SECONDS,))
                self.db.execute("DELETE FROM hybrid_uploads WHERE updated<?",(now-self.UPLOAD_TTL_SECONDS,))

    def _reserve_upload(self, clip_id, source_digest, revision, part_count, total_size, now):
        if not 1 <= total_size <= self.MAX_BYTES or total_size > self.MAX_STAGING_BYTES:
            raise ValueError("Proxy fora do limite de armazenamento")
        expected=(total_size+self.PART_BYTES-1)//self.PART_BYTES
        if not 1 <= part_count <= expected or part_count != expected:
            raise ValueError("Quantidade de partes inválida")
        if shutil.disk_usage(self.data_dir).free < self.MIN_FREE_BYTES:
            raise OSError("Espaço livre abaixo da reserva híbrida")
        with self.db:
            other=self.db.execute("SELECT COALESCE(SUM(total_size),0),COUNT(*) FROM hybrid_uploads WHERE updated>=? AND clip_id<>?",
                                  (now-self.UPLOAD_TTL_SECONDS,clip_id)).fetchone()
            if other[1] >= self.MAX_ACTIVE_UPLOADS or int(other[0])+total_size > self.MAX_STAGING_BYTES:
                raise BlockingIOError("Orçamento de uploads VPS ocupado")
            if self.db.execute("SELECT 1 FROM hybrid_tombstones WHERE clip_id=?",(clip_id,)).fetchone():
                raise ValueError("Clipe excluído; tombstone persistente")
            old=self.db.execute("SELECT * FROM hybrid_uploads WHERE clip_id=?",(clip_id,)).fetchone()
            if old and (old["source_digest"],old["revision"],old["part_count"],old["total_size"]) != (source_digest,revision,part_count,total_size):
                directory=self._upload_dir(old["clip_id"],old["source_digest"],old["revision"])
                if not directory.is_symlink():shutil.rmtree(directory,ignore_errors=True)
                self.db.execute("DELETE FROM hybrid_upload_parts WHERE clip_id=?",(clip_id,))
                self.db.execute("DELETE FROM hybrid_uploads WHERE clip_id=?",(clip_id,))
            self.db.execute("INSERT INTO hybrid_uploads(clip_id,source_digest,revision,part_count,total_size,updated) VALUES(?,?,?,?,?,?) ON CONFLICT(clip_id) DO UPDATE SET updated=excluded.updated",
                            (clip_id,source_digest,revision,part_count,total_size,now))

    def upload_progress(self, clip_id, source_digest, revision, now=None):
        self._valid_identity(clip_id,source_digest,revision)
        now=time.time() if now is None else float(now)
        candidate=self.db.execute("SELECT digest,revision,metadata_json FROM hybrid_candidates WHERE clip_id=? AND state<>'DELETED'",(clip_id,)).fetchone()
        if candidate and candidate["revision"]==revision:
            metadata=json.loads(candidate["metadata_json"])
            if metadata.get("source_digest")==source_digest:
                return {"complete":True,"parts":{}}
        upload=self.db.execute("SELECT * FROM hybrid_uploads WHERE clip_id=?",(clip_id,)).fetchone()
        if not upload or (upload["source_digest"],upload["revision"])!=(source_digest,revision):
            return {"complete":False,"parts":{}}
        parts={str(row["part_index"]):{"sha256":row["part_digest"],"size":row["size"]}
               for row in self.db.execute("SELECT * FROM hybrid_upload_parts WHERE clip_id=? ORDER BY part_index",(clip_id,))}
        return {"complete":False,"parts":parts}

    def accept_part(self, clip_id, source_digest, revision, part_index, part_count,
                    total_size, part_digest, stream, size, now=None):
        now=time.time() if now is None else float(now)
        self._valid_identity(clip_id,source_digest,revision)
        if type(part_index) is not int or type(part_count) is not int or not 0<=part_index<part_count:
            raise ValueError("Índice de parte inválido")
        if not re.fullmatch(r"[a-f0-9]{64}",str(part_digest or "")):
            raise ValueError("Hash da parte inválido")
        expected_size=min(self.PART_BYTES,total_size-part_index*self.PART_BYTES)
        if size!=expected_size or size<=0:
            raise ValueError("Tamanho de parte inválido")
        self._reserve_upload(clip_id,source_digest,revision,part_count,total_size,now)
        directory=self._upload_dir(clip_id,source_digest,revision)
        directory.mkdir(mode=0o700,parents=True,exist_ok=True)
        if directory.is_symlink():raise ValueError("Diretório de upload simbólico")
        target=directory/f"part-{part_index:03d}.bin"
        existing=self.db.execute("SELECT part_digest,size FROM hybrid_upload_parts WHERE clip_id=? AND part_index=?",(clip_id,part_index)).fetchone()
        if existing:
            if existing["part_digest"]!=part_digest or existing["size"]!=size:
                raise ValueError("Parte repetida com hash diferente")
            if target.is_file() and not target.is_symlink():return True
        if target.is_symlink():raise ValueError("Parte simbólica")
        temporary=directory/f".{part_index:03d}.partial"
        digest=hashlib.sha256();remaining=size
        try:
            with temporary.open("xb") as output:
                while remaining:
                    block=stream.read(min(256*1024,remaining))
                    if not block:raise ValueError("Parte interrompida")
                    output.write(block);digest.update(block);remaining-=len(block)
                output.flush();__import__("os").fsync(output.fileno())
            if digest.hexdigest()!=part_digest:raise ValueError("Hash da parte não confere")
            temporary.replace(target)
            with self.db:
                self.db.execute("INSERT INTO hybrid_upload_parts(clip_id,part_index,part_digest,size) VALUES(?,?,?,?) ON CONFLICT(clip_id,part_index) DO UPDATE SET part_digest=excluded.part_digest,size=excluded.size",
                                (clip_id,part_index,part_digest,size))
                self.db.execute("UPDATE hybrid_uploads SET updated=? WHERE clip_id=?",(now,clip_id))
            return True
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise

    def _managed_storage_bytes(self):
        paths=set()
        for row in self.db.execute("SELECT media_path FROM hybrid_candidates WHERE state<>'DELETED'"):
            path=Path(row["media_path"])
            try:
                if path.is_symlink():continue
                resolved=path.resolve(strict=True)
                if resolved.parent==self.media_dir and resolved.is_file():paths.add(resolved)
            except OSError:pass
        clips=self.data_dir/"clips"
        if clips.is_dir() and not clips.is_symlink():
            for path in clips.glob("hybrid-*.mp4"):
                try:
                    if not path.is_symlink() and path.resolve(strict=True).parent==clips.resolve():paths.add(path.resolve())
                except OSError:pass
        return sum(path.stat().st_size for path in paths if path.is_file() and not path.is_symlink())

    def _check_managed_storage_budget(self, incoming_size):
        used=self._managed_storage_bytes()
        if used+2*int(incoming_size)>self.MAX_MANAGED_BYTES:
            raise BlockingIOError("Orçamento de armazenamento híbrido esgotado")

    def accept_candidate_file(self, clip_id, media_path, digest, revision, metadata, now=None):
        import os
        now=time.time() if now is None else float(now)
        if not re.fullmatch(r"[a-f0-9]{32}",str(clip_id or "")) or type(revision) is not int or revision<1:
            raise ValueError("ID de clipe ou revisão inválida")
        path=Path(media_path)
        if path.is_symlink() or not path.is_file() or not 1<=path.stat().st_size<=self.MAX_BYTES:
            raise ValueError("Proxy fora do limite")
        self._check_managed_storage_budget(path.stat().st_size)
        actual=_file_sha256(path)
        if not re.fullmatch(r"[a-f0-9]{64}",str(digest or "")) or actual!=digest:
            raise ValueError("Hash do proxy não confere")
        clean=self._metadata(metadata)
        encoded=json.dumps(clean,ensure_ascii=False,sort_keys=True,separators=(",",":"))
        with self.db:
            if self.db.execute("SELECT 1 FROM hybrid_tombstones WHERE clip_id=?",(clip_id,)).fetchone():return None
            old=self.db.execute("SELECT * FROM hybrid_candidates WHERE clip_id=?",(clip_id,)).fetchone()
            if old:
                if old["digest"]==digest and old["revision"]==revision:
                    path.unlink(missing_ok=True);return dict(old)
                if revision<=old["revision"]:raise ValueError("Revisão obsoleta")
            target=self.media_dir/(clip_id+"-"+digest+".mp4")
            if target.is_symlink():raise ValueError("Destino de proxy irregular")
            if target.exists() and (not target.is_file() or _file_sha256(target)!=digest):
                raise ValueError("Destino de proxy irregular")
            if path.resolve()!=target.resolve():
                if target.exists():path.unlink(missing_ok=True)
                else:os.replace(path,target)
            if old and Path(old["media_path"]).resolve()!=target.resolve():self._remove_managed(old["media_path"])
            self.db.execute("INSERT INTO hybrid_candidates(clip_id,digest,revision,metadata_json,media_path,state,created,updated) VALUES(?,?,?,?,?,'PENDING',?,?) ON CONFLICT(clip_id) DO UPDATE SET digest=excluded.digest,revision=excluded.revision,metadata_json=excluded.metadata_json,media_path=excluded.media_path,state='PENDING',updated=excluded.updated",
                            (clip_id,digest,revision,encoded,str(target),now,now))
            return dict(self.db.execute("SELECT * FROM hybrid_candidates WHERE clip_id=?",(clip_id,)).fetchone())

    def finalize_parts(self, clip_id, source_digest, revision, part_count, total_size,
                       media_digest, metadata, now=None):
        now=time.time() if now is None else float(now)
        self._valid_identity(clip_id,source_digest,revision)
        clean=self._metadata(metadata)
        if clean.get("source_digest")!=source_digest:raise ValueError("Hash de origem inválido")
        self._reserve_upload(clip_id,source_digest,revision,part_count,total_size,now)
        rows=self.db.execute("SELECT * FROM hybrid_upload_parts WHERE clip_id=? ORDER BY part_index",(clip_id,)).fetchall()
        if len(rows)!=part_count or [row["part_index"] for row in rows]!=list(range(part_count)):
            raise ValueError("Partes incompletas")
        fd,name=tempfile.mkstemp(prefix=".assembling-",suffix=".partial",dir=self.media_dir)
        stage=Path(name)
        digest=hashlib.sha256();total=0
        try:
            with __import__("os").fdopen(fd,"wb") as output:
                for row in rows:
                    directory=self._upload_dir(clip_id,source_digest,revision)
                    part=directory/f"part-{row['part_index']:03d}.bin"
                    if part.is_symlink() or not part.is_file() or part.stat().st_size!=row["size"]:
                        raise ValueError("Parte ausente")
                    part_hash=hashlib.sha256()
                    with part.open("rb") as source:
                        while block:=source.read(256*1024):
                            total+=len(block)
                            if total>self.MAX_BYTES:raise ValueError("Proxy fora do limite")
                            part_hash.update(block);digest.update(block);output.write(block)
                    if part_hash.hexdigest()!=row["part_digest"]:raise ValueError("Hash da parte não confere")
                output.flush();__import__("os").fsync(output.fileno())
            if total!=total_size or digest.hexdigest()!=media_digest:raise ValueError("Hash ou tamanho total não confere")
            candidate=self.accept_candidate_file(clip_id,stage,media_digest,revision,clean,now)
            if candidate:
                directory=self._upload_dir(clip_id,source_digest,revision)
                if not directory.is_symlink():shutil.rmtree(directory,ignore_errors=True)
                with self.db:
                    self.db.execute("DELETE FROM hybrid_upload_parts WHERE clip_id=?",(clip_id,))
                    self.db.execute("DELETE FROM hybrid_uploads WHERE clip_id=?",(clip_id,))
            return candidate
        finally:
            stage.unlink(missing_ok=True)

    def accept_stream(self, clip_id, stream, size, digest, revision, metadata, now=None):
        import os
        if type(size) is not int or not 1<=size<=self.MAX_BYTES:
            raise ValueError("Proxy fora do limite")
        fd,name=tempfile.mkstemp(prefix=".legacy-",suffix=".partial",dir=self.incoming_dir)
        path=Path(name);hasher=hashlib.sha256();remaining=size
        try:
            with os.fdopen(fd,"wb") as output:
                while remaining:
                    block=stream.read(min(256*1024,remaining))
                    if not block:raise ValueError("Upload interrompido")
                    output.write(block);hasher.update(block);remaining-=len(block)
                output.flush();os.fsync(output.fileno())
            if hasher.hexdigest()!=digest:raise ValueError("Hash do proxy não confere")
            return self.accept_candidate_file(clip_id,path,digest,revision,metadata,now)
        finally:path.unlink(missing_ok=True)

    def accept_candidate(self, clip_id, media, digest, revision, metadata, now=None):
        if not isinstance(media,(bytes,bytearray)) or not 1<=len(media)<=self.MAX_BYTES:
            raise ValueError("Proxy fora do limite")
        fd,name=tempfile.mkstemp(prefix=".legacy-",suffix=".mp4",dir=self.media_dir)
        path=Path(name)
        try:
            with __import__("os").fdopen(fd,"wb") as stream:
                stream.write(media);stream.flush();__import__("os").fsync(stream.fileno())
            return self.accept_candidate_file(clip_id,path,digest,revision,metadata,now)
        finally:path.unlink(missing_ok=True)

    def get(self, clip_id):
        row=self.db.execute("SELECT * FROM hybrid_candidates WHERE clip_id=?",(clip_id,)).fetchone()
        if row:
            item=dict(row);item["metadata"]=json.loads(item.pop("metadata_json"))
            item["source_digest"]=item["metadata"].get("source_digest") or item["digest"]
            return item
        if self.db.execute("SELECT 1 FROM hybrid_tombstones WHERE clip_id=?",(clip_id,)).fetchone():
            return {"clip_id":clip_id,"state":"DELETED"}
        return None

    def retry_analysis(self, clip_id, source_digest, revision, now=None):
        now=time.time() if now is None else float(now)
        self._valid_identity(clip_id,source_digest,revision)
        item=self.get(clip_id)
        if not item:return None
        if item.get("state")=="DELETED":raise ValueError("Clipe excluído")
        if item.get("source_digest")!=source_digest or item.get("revision")!=revision:
            raise ValueError("Revisão híbrida obsoleta")
        data_dir=self.data_dir
        publisher_home=Path(__import__("os").environ.get("CORTALIVE_PUBLISHER_HOME",str(data_dir/"publisher")))
        from publisher_local.queue_local import Queue
        from publisher_local.gemini_worker import init as init_gemini
        q=Queue(publisher_home,data_dir)
        try:
            q.scan();init_gemini(q)
            clip=q.db.execute("SELECT digest FROM clips WHERE id=? AND state IN ('REVIEW','READY')",(clip_id,)).fetchone()
            if not clip:return {"clip_id":clip_id,"digest":source_digest,"revision":revision,"state":"UNAVAILABLE"}
            row=q.db.execute("SELECT state FROM gemini_work WHERE clip_id=? AND digest=? ORDER BY updated DESC LIMIT 1",(clip_id,clip["digest"])).fetchone()
            if row and row["state"] in ("FAILED","RETRY_WAIT"):
                q.db.execute("UPDATE gemini_work SET state='PENDING',retry_at=0,attempts=0,updated=?,result_json='',error_code='' WHERE clip_id=? AND digest=? AND state IN ('FAILED','RETRY_WAIT')",
                             (now,clip_id,clip["digest"]))
                q.db.commit();state="PENDING"
            else:state=row["state"] if row else "PENDING"
            return {"clip_id":clip_id,"digest":source_digest,"revision":revision,"state":state}
        finally:q.db.close()

    def _remove_managed(self, raw_path):
        path=Path(raw_path)
        if path.is_symlink():return
        try:
            resolved=path.resolve(strict=False)
            if resolved.parent==self.media_dir and resolved.name.endswith(".mp4"):resolved.unlink(missing_ok=True)
        except OSError:pass

    def tombstone(self, clip_id, now=None):
        now=time.time() if now is None else float(now)
        if not re.fullmatch(r"[a-f0-9]{32}",str(clip_id or "")):raise ValueError("ID de clipe inválido")
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO hybrid_tombstones(clip_id,created) VALUES(?,?)",(clip_id,now))
            row=self.db.execute("SELECT media_path FROM hybrid_candidates WHERE clip_id=?",(clip_id,)).fetchone()
            if row:
                self._remove_managed(row["media_path"])
                self.db.execute("UPDATE hybrid_candidates SET state='DELETED',updated=? WHERE clip_id=?",(now,clip_id))
            uploads=self.db.execute("SELECT source_digest,revision FROM hybrid_uploads WHERE clip_id=?",(clip_id,)).fetchall()
            for upload in uploads:
                directory=self._upload_dir(clip_id,upload["source_digest"],upload["revision"])
                if not directory.is_symlink():shutil.rmtree(directory,ignore_errors=True)
            self.db.execute("DELETE FROM hybrid_upload_parts WHERE clip_id=?",(clip_id,))
            self.db.execute("DELETE FROM hybrid_uploads WHERE clip_id=?",(clip_id,))
        return True


def _file_sha256(path):
    digest=hashlib.sha256()
    with Path(path).open("rb") as source:
        while block:=source.read(256*1024):digest.update(block)
    return digest.hexdigest()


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
    if target.exists() and (target.is_symlink() or _file_sha256(target) != candidate["digest"]):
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
                  "capture_accepted":int(metadata.get("capture_accepted") is True),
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
                queue.db.execute("UPDATE clips SET filename=?,digest=?,score=?,duration=?,caption=?,created=?,state='REVIEW',source_name=?,source_platform=?,capture_accepted=? WHERE id=?",
                    (filename,sha,metadata["score"],metadata["duration"],caption,now,metadata.get("source_name", ""),metadata.get("source_platform", ""),int(metadata.get("capture_accepted") is True),clip_id))
                if queue.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='gemini_work'").fetchone():
                    queue.db.execute("UPDATE gemini_work SET state='CLEANUP',error_code='REMOTE_REVISION_CHANGED',result_json='' WHERE clip_id=? AND digest<>? AND remote_name<>''",(clip_id,sha))
                    queue.db.execute("DELETE FROM gemini_work WHERE clip_id=? AND digest<>? AND remote_name=''",(clip_id,sha))
                queue.db.commit()
            else:
                queue.db.execute("""INSERT OR IGNORE INTO clips
                    (id,filename,digest,score,duration,caption,created,state,source_name,source_platform,capture_accepted)
                    VALUES(?,?,?,?,?,?,?,'REVIEW',?,?,?)""",
                    (clip_id,filename,sha,metadata["score"],metadata["duration"],caption,now,metadata.get("source_name", ""),metadata.get("source_platform", ""),int(metadata.get("capture_accepted") is True)))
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
