"""Durable, idempotent outbox for Termux/VPS hybrid synchronization."""
from __future__ import annotations

import json
import re
import sqlite3
import time
import uuid
from pathlib import Path


class HybridOutbox:
    MAX_ATTEMPTS = 5
    MAX_MEDIA_BYTES = 32 * 1024 * 1024
    MAX_BACKOFF = 300

    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path, timeout=8)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA busy_timeout=8000")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS hybrid_events(
                event_id TEXT PRIMARY KEY,
                clip_id TEXT NOT NULL,
                action TEXT NOT NULL CHECK(action IN ('ANALYZE','DELETE')),
                digest TEXT NOT NULL DEFAULT '',
                revision INTEGER NOT NULL DEFAULT 0,
                payload_json TEXT NOT NULL DEFAULT '{}',
                state TEXT NOT NULL DEFAULT 'PENDING',
                attempts INTEGER NOT NULL DEFAULT 0,
                created REAL NOT NULL,
                updated REAL NOT NULL,
                next_attempt REAL NOT NULL DEFAULT 0,
                lease_until REAL NOT NULL DEFAULT 0,
                last_error TEXT NOT NULL DEFAULT '',
                result_json TEXT NOT NULL DEFAULT '',
                sent_at REAL NOT NULL DEFAULT 0,
                source_manifest_json TEXT NOT NULL DEFAULT '',
                stage TEXT NOT NULL DEFAULT 'queued',
                bytes_transferred INTEGER NOT NULL DEFAULT 0,
                prep_ms INTEGER NOT NULL DEFAULT 0,
                upload_ms INTEGER NOT NULL DEFAULT 0,
                gemini_wait_ms INTEGER NOT NULL DEFAULT 0,
                manual_retry INTEGER NOT NULL DEFAULT 0,
                polls INTEGER NOT NULL DEFAULT 0,
                failure_attempts INTEGER NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS hybrid_events_due
                ON hybrid_events(state,next_attempt,created);
            CREATE TABLE IF NOT EXISTS hybrid_tombstones(
                clip_id TEXT PRIMARY KEY,
                created REAL NOT NULL,
                event_id TEXT NOT NULL UNIQUE
            );
            CREATE TABLE IF NOT EXISTS hybrid_current(
                clip_id TEXT PRIMARY KEY,
                event_id TEXT NOT NULL,
                digest TEXT NOT NULL,
                revision INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS hybrid_scheduler(
                id INTEGER PRIMARY KEY CHECK(id=1), last_action TEXT NOT NULL
            );
            INSERT OR IGNORE INTO hybrid_scheduler(id,last_action) VALUES(1,'ANALYZE');
        """)
        columns={row[1] for row in self.db.execute("PRAGMA table_info(hybrid_events)")}
        if 'sent_at' not in columns:
            self.db.execute("ALTER TABLE hybrid_events ADD COLUMN sent_at REAL NOT NULL DEFAULT 0")
        if 'source_manifest_json' not in columns:
            self.db.execute("ALTER TABLE hybrid_events ADD COLUMN source_manifest_json TEXT NOT NULL DEFAULT ''")
        columns={row[1] for row in self.db.execute("PRAGMA table_info(hybrid_events)")}
        if 'stage' not in columns:
            self.db.execute("ALTER TABLE hybrid_events ADD COLUMN stage TEXT NOT NULL DEFAULT 'queued'")
        if 'bytes_transferred' not in columns:
            self.db.execute("ALTER TABLE hybrid_events ADD COLUMN bytes_transferred INTEGER NOT NULL DEFAULT 0")
        for field in ('prep_ms','upload_ms','gemini_wait_ms','manual_retry'):
            if field not in columns:self.db.execute(f"ALTER TABLE hybrid_events ADD COLUMN {field} INTEGER NOT NULL DEFAULT 0")
        if 'polls' not in columns:
            self.db.execute("ALTER TABLE hybrid_events ADD COLUMN polls INTEGER NOT NULL DEFAULT 0")
            self.db.execute("UPDATE hybrid_events SET polls=attempts WHERE sent_at>0")
        if 'failure_attempts' not in columns:
            self.db.execute("ALTER TABLE hybrid_events ADD COLUMN failure_attempts INTEGER NOT NULL DEFAULT 0")
            self.db.execute("UPDATE hybrid_events SET failure_attempts=CASE WHEN sent_at>0 THEN 0 ELSE attempts END")
        self.db.commit()

    def retry_failed_deletions(self,now=None):
        now=time.time() if now is None else float(now)
        with self.db:
            cur=self.db.execute(
                "UPDATE hybrid_events SET state='PENDING',failure_attempts=0,next_attempt=?,lease_until=0,updated=?,last_error='',stage='queued' WHERE action='DELETE' AND state='FAILED'",
                (now,now),
            )
            return cur.rowcount

    def summary(self):
        return _summary(self.db)

    def close(self):
        self.db.close()

    def update_progress(self, event_id, stage, bytes_transferred=None, duration_ms=None, now=None):
        allowed={'queued','preparing','uploading','received','gemini','result','fallback','error'}
        if stage not in allowed:raise ValueError("Etapa híbrida inválida")
        now=time.time() if now is None else float(now)
        amount=None if bytes_transferred is None else max(0,min(self.MAX_MEDIA_BYTES,int(bytes_transferred)))
        duration=None if duration_ms is None else max(0,min(24*60*60*1000,int(duration_ms)))
        field={'preparing':'prep_ms','received':'upload_ms','gemini':'gemini_wait_ms'}.get(stage)
        fields=['stage=?','updated=?'];params=[stage,now]
        if amount is not None:fields.append('bytes_transferred=?');params.append(amount)
        if duration is not None and field:fields.append(field+'=?');params.append(duration)
        params.append(event_id)
        with self.db:
            return self.db.execute("UPDATE hybrid_events SET "+','.join(fields)+" WHERE event_id=? AND state='IN_FLIGHT'",params).rowcount==1

    def retry_failed_analysis(self, clip_id, now=None):
        now=time.time() if now is None else float(now)
        if not re.fullmatch(r"[a-f0-9]{32}",str(clip_id or "")):
            raise ValueError("ID de clipe inválido")
        if self.db.execute("SELECT 1 FROM hybrid_tombstones WHERE clip_id=?",(clip_id,)).fetchone():
            return 0
        row=self.db.execute("SELECT event_id FROM hybrid_current WHERE clip_id=?",(clip_id,)).fetchone()
        if not row:return 0
        with self.db:
            return self.db.execute("UPDATE hybrid_events SET state='PENDING',failure_attempts=0,next_attempt=?,lease_until=0,last_error='',stage='queued',bytes_transferred=0,manual_retry=1,updated=? WHERE event_id=? AND action='ANALYZE' AND state='FAILED'",
                                   (now,now,row['event_id'])).rowcount


    def _remove_proxy(self,event_id):
        if not re.fullmatch(r"[a-f0-9]{32}",str(event_id or "")):return
        directory=self.path.parent/"hybrid-proxy"
        path=directory/(event_id+".mp4")
        if path.is_symlink():return
        try:
            if path.resolve(strict=False).parent==directory.resolve():
                path.unlink(missing_ok=True)
        except OSError:pass

    def enqueue_analysis(self, clip_id, digest, revision, payload, now=None, source_manifest=None):
        now = time.time() if now is None else float(now)
        if not re.fullmatch(r"[a-f0-9]{32}", str(clip_id or "")):
            raise ValueError("ID de clipe inválido")
        if not re.fullmatch(r"[a-f0-9]{64}", str(digest or "")):
            raise ValueError("Hash de mídia inválido")
        if type(revision) is not int or revision < 1:
            raise ValueError("Revisão inválida")
        if not isinstance(payload, dict):
            raise ValueError("Metadados inválidos")
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        stale_event_id=None
        with self.db:
            if self.db.execute("SELECT 1 FROM hybrid_tombstones WHERE clip_id=?", (clip_id,)).fetchone():
                return None
            current = self.db.execute(
                "SELECT event_id,digest,revision FROM hybrid_current WHERE clip_id=?", (clip_id,)
            ).fetchone()
            if current and current["digest"] == digest and current["revision"] == revision:
                return current["event_id"]
            if current:
                stale_event_id=current["event_id"]
                self.db.execute(
                    "UPDATE hybrid_events SET state='STALE',updated=? WHERE event_id=? AND state<>'DONE'",
                    (now, current["event_id"]),
                )
            event_id = uuid.uuid4().hex
            self.db.execute(
                """INSERT INTO hybrid_events
                   (event_id,clip_id,action,digest,revision,payload_json,state,created,updated,next_attempt,source_manifest_json)
                   VALUES(?,?,'ANALYZE',?,?,?,'PENDING',?,?,?,?)""",
                (event_id, clip_id, digest, revision, encoded, now, now, now,
                 json.dumps(source_manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")) if source_manifest else ""),
            )
            self.db.execute(
                """INSERT INTO hybrid_current(clip_id,event_id,digest,revision) VALUES(?,?,?,?)
                   ON CONFLICT(clip_id) DO UPDATE SET
                   event_id=excluded.event_id,digest=excluded.digest,revision=excluded.revision""",
                (clip_id, event_id, digest, revision),
            )
        if stale_event_id:self._remove_proxy(stale_event_id)
        return event_id

    def enqueue_candidate(self, clip_id, digest, payload, now=None, source_manifest=None):
        now = time.time() if now is None else float(now)
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        current = self.db.execute(
            "SELECT c.event_id,c.digest,c.revision,e.payload_json FROM hybrid_current c "
            "JOIN hybrid_events e ON e.event_id=c.event_id WHERE c.clip_id=?", (clip_id,)
        ).fetchone()
        if current and current["digest"] == digest and current["payload_json"] == encoded:
            return current["event_id"]
        revision = int(current["revision"] + 1) if current else 1
        return self.enqueue_analysis(clip_id, digest, revision, payload, now=now, source_manifest=source_manifest)

    def has_source_candidate(self, clip_id):
        return bool(self.db.execute(
            "SELECT 1 FROM hybrid_current c JOIN hybrid_events e ON e.event_id=c.event_id "
            "WHERE c.clip_id=? AND instr(e.source_manifest_json, 'files')>0", (clip_id,)
        ).fetchone())

    def tombstone(self, clip_id, now=None, local_only=False):
        now = time.time() if now is None else float(now)
        if not re.fullmatch(r"[a-f0-9]{32}", str(clip_id or "")):
            raise ValueError("ID de clipe inválido")
        with self.db:
            found = self.db.execute(
                "SELECT event_id FROM hybrid_tombstones WHERE clip_id=?", (clip_id,)
            ).fetchone()
            if found:
                if local_only:self.db.execute("UPDATE hybrid_events SET state='DONE',updated=?,lease_until=0 WHERE event_id=? AND action='DELETE'",(now,found['event_id']))
                return found["event_id"]
            event_id = uuid.uuid4().hex
            self.db.execute(
                "INSERT INTO hybrid_tombstones(clip_id,created,event_id) VALUES(?,?,?)",
                (clip_id, now, event_id),
            )
            self.db.execute(
                "UPDATE hybrid_events SET state='CANCELLED',updated=? WHERE clip_id=? AND action='ANALYZE' AND state<>'DONE'",
                (now, clip_id),
            )
            analysis_events=[row[0] for row in self.db.execute(
                "SELECT event_id FROM hybrid_events WHERE clip_id=? AND action='ANALYZE'",(clip_id,))]
            self.db.execute(
                """INSERT INTO hybrid_events
                   (event_id,clip_id,action,state,created,updated,next_attempt)
                   VALUES(?,?,'DELETE',?,?,?,?)""",
                (event_id, clip_id, 'DONE' if local_only else 'PENDING', now, now, now),
            )
        for analysis_event in analysis_events:self._remove_proxy(analysis_event)
        return event_id

    def pending(self, limit=20, now=None):
        now = time.time() if now is None else float(now)
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("Limite inválido")
        with self.db:
            self.db.execute(
                """UPDATE hybrid_events SET state=CASE WHEN sent_at>0 THEN 'SENT' ELSE 'RETRY' END,next_attempt=?,updated=?
                   WHERE state='IN_FLIGHT' AND lease_until<=?""",
                (now, now, now),
            )
        last_action=self.db.execute("SELECT last_action FROM hybrid_scheduler WHERE id=1").fetchone()[0]
        preferred='ANALYZE' if last_action=='DELETE' else 'DELETE'
        rows = self.db.execute(
            """SELECT * FROM hybrid_events
               WHERE state IN ('PENDING','RETRY') AND next_attempt<=?
               ORDER BY CASE WHEN action=? THEN 0 ELSE 1 END,next_attempt,created,event_id LIMIT ?""",
            (now, preferred, limit),
        ).fetchall()
        return [dict(row) for row in rows]

    def due_sent(self, limit=20, now=None):
        now = time.time() if now is None else float(now)
        rows = self.db.execute(
            "SELECT * FROM hybrid_events WHERE state='SENT' AND next_attempt<=? ORDER BY next_attempt,created LIMIT ?",
            (now, max(1, min(100, int(limit)))),
        ).fetchall()
        return [dict(row) for row in rows]


    def defer_in_flight(self, event_id, now=None, poll_after=30):
        """Release a lease without spending a retry while local output is still pending."""
        now=time.time() if now is None else float(now)
        delay=max(5,min(600,int(poll_after)))
        with self.db:
            return self.db.execute(
                "UPDATE hybrid_events SET state='RETRY',attempts=MAX(0,attempts-1),failure_attempts=MAX(0,failure_attempts-1),next_attempt=?,updated=?,lease_until=0 "
                "WHERE event_id=? AND state='IN_FLIGHT'",
                (now+delay,now,event_id),
            ).rowcount==1

    def mark_sent(self, event_id, now=None, poll_after=30):
        now = time.time() if now is None else float(now)
        delay = max(5, min(600, int(poll_after)))
        with self.db:
            cur = self.db.execute(
                "UPDATE hybrid_events SET state='SENT',failure_attempts=0,sent_at=coalesce(nullif(sent_at,0),?),next_attempt=?,updated=?,lease_until=0,last_error='',manual_retry=0 WHERE event_id=? AND state='IN_FLIGHT'",
                (now, now + delay, now, event_id),
            )
            return cur.rowcount == 1

    def defer_sent(self, event_id, now=None, poll_after=30):
        return self.mark_sent(event_id, now=now, poll_after=poll_after)

    def mark_attempt(self, event_id, now=None, lease_seconds=60):
        now = time.time() if now is None else float(now)
        with self.db:
            row=self.db.execute("SELECT action FROM hybrid_events WHERE event_id=? AND state IN ('PENDING','RETRY','SENT') AND next_attempt<=?",(event_id,now)).fetchone()
            if not row:return False
            cur = self.db.execute(
                """UPDATE hybrid_events SET state='IN_FLIGHT',
                   attempts=attempts+CASE WHEN state='SENT' THEN 0 ELSE 1 END,
                   failure_attempts=failure_attempts+CASE WHEN state='SENT' THEN 0 ELSE 1 END,
                   polls=polls+CASE WHEN state='SENT' THEN 1 ELSE 0 END,
                   lease_until=?,updated=? WHERE event_id=? AND state IN ('PENDING','RETRY','SENT')
                   AND next_attempt<=?""",
                (now + max(5, min(600, int(lease_seconds))), now, event_id, now),
            )
            if cur.rowcount==1:
                self.db.execute("UPDATE hybrid_scheduler SET last_action=? WHERE id=1",(row['action'],))
                return True
            return False

    @staticmethod
    def _safe_error(error):
        text = str(error or "remote_error")[:180]
        text = re.sub(r"(?i)(bearer\s+)[^\s,;]+", r"\1[redacted]", text)
        text = re.sub(r"(?i)(api[_-]?key|token|password|secret)(\s*[=:]\s*)[^\s,;]+",
                      r"\1\2[redacted]", text)
        return text

    def retry(self, event_id, now=None, error="remote_error"):
        now = time.time() if now is None else float(now)
        row = self.db.execute(
            "SELECT attempts,failure_attempts,state,sent_at,polls FROM hybrid_events WHERE event_id=?", (event_id,)
        ).fetchone()
        if not row or row["state"] != "IN_FLIGHT":
            return None
        sent_at=row['sent_at']
        if row["failure_attempts"] >= self.MAX_ATTEMPTS:
            with self.db:
                self.db.execute(
                    "UPDATE hybrid_events SET state='FAILED',stage='error',updated=?,lease_until=0,last_error=? WHERE event_id=?",
                    (now, self._safe_error(error), event_id),
                )
            return None
        count=row['polls'] if sent_at else row['failure_attempts']
        delay = min(self.MAX_BACKOFF, 5 * (2 ** min(6,max(0,count - 1))))
        state='SENT' if sent_at else 'RETRY'
        with self.db:
            self.db.execute(
                """UPDATE hybrid_events SET state=?,stage=CASE WHEN ? LIKE 'PREPARE_%' THEN 'preparing' ELSE 'uploading' END,next_attempt=?,updated=?,lease_until=0,last_error=?
                   WHERE event_id=? AND state='IN_FLIGHT'""",
                (state, self._safe_error(error), now + delay, now, self._safe_error(error), event_id),
            )
        return delay

    def complete_analysis(self, event_id, digest, revision, result, now=None):
        now = time.time() if now is None else float(now)
        if not isinstance(result, dict):
            return False
        encoded = json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        with self.db:
            row = self.db.execute(
                """SELECT e.clip_id,e.digest,e.revision,e.state,c.event_id AS current_event,
                          t.clip_id AS deleted
                   FROM hybrid_events e
                   LEFT JOIN hybrid_current c ON c.clip_id=e.clip_id
                   LEFT JOIN hybrid_tombstones t ON t.clip_id=e.clip_id
                   WHERE e.event_id=? AND e.action='ANALYZE'""",
                (event_id,),
            ).fetchone()
            if (not row or row["state"] in ("STALE", "CANCELLED", "FAILED")
                    or row["deleted"] or row["current_event"] != event_id
                    or row["digest"] != digest or row["revision"] != revision):
                return False
            cur = self.db.execute(
                """UPDATE hybrid_events SET state='DONE',stage='result',updated=?,lease_until=0,
                   result_json=?,last_error='' WHERE event_id=? AND state IN ('PENDING','RETRY','IN_FLIGHT','SENT')""",
                (now, encoded, event_id),
            )
            return cur.rowcount == 1

    def fail(self, event_id, error, now=None):
        now = time.time() if now is None else float(now)
        with self.db:
            cur=self.db.execute(
                "UPDATE hybrid_events SET state='FAILED',stage='error',updated=?,lease_until=0,last_error=? WHERE event_id=? AND state<>'DONE'",
                (now,self._safe_error(error),event_id),
            )
            return cur.rowcount == 1

    def complete_delete(self, event_id, now=None):
        now = time.time() if now is None else float(now)
        with self.db:
            cur = self.db.execute(
                "UPDATE hybrid_events SET state='DONE',updated=?,lease_until=0,last_error='' WHERE event_id=? AND action='DELETE' AND state IN ('PENDING','RETRY','IN_FLIGHT','SENT')",
                (now, event_id),
            )
            return cur.rowcount == 1


def _summary(db):
    rows=db.execute("SELECT action,state,COUNT(*) AS count FROM hybrid_events GROUP BY action,state").fetchall()
    counts={row['action']+":"+row['state']:int(row['count']) for row in rows}
    pending_deletes=sum(int(row['count']) for row in rows
                        if row['action']=='DELETE' and row['state'] not in ('DONE','CANCELLED'))
    pending_analyses=sum(int(row['count']) for row in rows
                         if row['action']=='ANALYZE' and row['state'] in ('PENDING','RETRY','IN_FLIGHT','SENT'))
    failed=sum(int(row['count']) for row in rows if row['state']=='FAILED')
    recent=db.execute("SELECT action,clip_id,state,stage,attempts,failure_attempts,polls,last_error,bytes_transferred,prep_ms,upload_ms,gemini_wait_ms,updated FROM hybrid_events WHERE state NOT IN ('DONE','CANCELLED','STALE') ORDER BY updated DESC LIMIT 12").fetchall()
    return {'pending_analysis':pending_analyses,'pending_deletions':pending_deletes,
            'failed':failed,'unavailable_analysis':counts.get('ANALYZE:UNAVAILABLE',0),'counts':counts,'recent':[dict(row) for row in recent]}


def read_summary(path, timeout=.4):
    """Read status without creating a database, migrating, or waiting for a writer."""
    from contextlib import closing
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True,timeout=timeout)) as db:
        db.row_factory=sqlite3.Row
        return _summary(db)
