"""Optional second pass for pending clips only. Never publishes."""
import contextlib
import fcntl
import os
import tempfile
import time
from pathlib import Path
from publisher_local.context_audio import idle, audio_slot_available, guarded_run, whisper_binary, AnalysisDeferred
from publisher_local.queue_local import clip_path, digest, connect_source
from publisher_local.metadata import usable_fragments, meaningful, repetitive, reusable_transcript

def memory_ok():
    try:
        from core.heavy_work import require_adaptive_work
        require_adaptive_work()
        return next(int(x.split()[1]) for x in Path('/proc/meminfo').read_text().splitlines() if x.startswith('MemAvailable:')) >= 2500000
    except (OSError, ValueError, StopIteration, IndexError):
        return False

def init(q):
    q.db.execute("""CREATE TABLE IF NOT EXISTS audio_refinement(
        clip_id TEXT NOT NULL,digest TEXT NOT NULL,old_text TEXT NOT NULL,
        new_text TEXT NOT NULL,state TEXT NOT NULL,created REAL NOT NULL,
        PRIMARY KEY(clip_id,digest))""")
    q.db.execute('CREATE TABLE IF NOT EXISTS writer_drafts(clip_id TEXT PRIMARY KEY,digest TEXT NOT NULL,draft TEXT NOT NULL,created REAL NOT NULL)')
    q.db.commit()

def eligible(q,ident,sha):
    return q.db.execute("""SELECT 1 FROM clips c WHERE c.id=? AND c.digest=?
        AND c.state IN ('REVIEW','READY')
        AND NOT EXISTS(SELECT 1 FROM zernio_submissions s WHERE s.clip_id=c.id)""",(ident,sha)).fetchone() is not None

def candidate_ok(text,duration):
    return reusable_transcript(text,duration) and not repetitive(text)

def store(q,row,new):
    old=row['text']
    state='READY' if candidate_ok(new,row['duration']) else 'INSUFFICIENT'
    # Preserve both texts, do not assume a longer transcription is more accurate.
    with q.db:
        if not eligible(q,row['id'],row['digest']):return 'SMALL_ADIADO'
        current=q.db.execute('SELECT text FROM publication_transcripts WHERE clip_id=? AND digest=?',(row['id'],row['digest'])).fetchone()
        if not current or current[0]!=old:return 'SMALL_ADIADO'
        q.db.execute('INSERT OR IGNORE INTO audio_refinement VALUES(?,?,?,?,?,?)',
            (row['id'],row['digest'],old,new,state,time.time()))
        if state=='READY':
            # Retry the writer once with the second-pass evidence; never rewrite existing approved material.
            if q.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='writer_attempts'").fetchone():
                q.db.execute('DELETE FROM writer_attempts WHERE clip_id=? AND digest=?',(row['id'],row['digest']))
    return 'SMALL_CONTEXTO_PRONTO' if state=='READY' else 'SMALL_CONTEXTO_INSUFICIENTE'

def tick(q,visible_ids):
    model=q.home/'models'/'ggml-small-q5_1.bin'
    binary=whisper_binary()
    if not binary or not model.is_file():return 'SMALL_MODELO_AUSENTE'
    if not idle(q) or not audio_slot_available(q) or not memory_ok():return 'SMALL_AGUARDANDO_RECURSOS'
    init(q)
    rows=q.db.execute("""SELECT c.id,c.digest,c.filename,c.duration,t.text
        FROM clips c JOIN publication_transcripts t ON c.id=t.clip_id AND c.digest=t.digest
        WHERE c.state IN ('REVIEW','READY')
        AND NOT EXISTS(SELECT 1 FROM zernio_submissions s WHERE s.clip_id=c.id)
        AND NOT EXISTS(SELECT 1 FROM audio_refinement a WHERE a.clip_id=c.id AND a.digest=c.digest)
        AND NOT EXISTS(SELECT 1 FROM writer_drafts d WHERE d.clip_id=c.id AND d.digest=c.digest)
        ORDER BY c.created DESC,c.id""").fetchall()
    row=next((x for x in rows if x['id'] in visible_ids),None)
    if not row:return 'SEM_PENDENCIAS'
    def check():
        if (q.home/'context.stop').exists() or not idle(q) or not audio_slot_available(q):
            raise AnalysisDeferred('Refinamento interrompido para priorizar o motor.')
        if not eligible(q,row['id'],row['digest']):raise AnalysisDeferred('Clipe fora da revisão.')
        with contextlib.closing(connect_source(q.source)) as db:
            if not db.execute('SELECT 1 FROM clips WHERE id=?',(row['id'],)).fetchone():
                raise AnalysisDeferred('Clipe removido.')
    try:
        with (q.home/'context.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            check()
            video=clip_path(q.source,row['filename'])
            if digest(video)!=row['digest']:raise AnalysisDeferred('Arquivo alterado.')
            with tempfile.TemporaryDirectory(prefix='small-',dir=q.home) as tmp:
                root=Path(tmp); pieces=[]
                for start in range(0,min(151,int(row['duration']+0.99)),30):
                    check()
                    if not memory_ok():raise AnalysisDeferred('Memória disponível insuficiente.')
                    wav=root/'audio.wav'; out=root/'text'
                    wav.unlink(missing_ok=True); out.with_suffix('.txt').unlink(missing_ok=True)
                    print('SMALL — bloco',start//30+1,'clipe',row['id'],flush=True)
                    guarded_run(['nice','-n','15','ffmpeg','-nostdin','-v','error','-threads','1','-ss',f"{start:.6f}",'-i',str(video),'-t','30','-map','0:a:0','-ac','1','-ar','16000',str(wav)],90,check)
                    guarded_run(['nice','-n','15',binary,'-m',str(model),'-f',str(wav),'-l','pt','-t','4','-ng','-bs','1','-bo','1','-otxt','-of',str(out)],360,check)
                    piece=usable_fragments(out.with_suffix('.txt').read_text(encoding='utf8'))
                    if piece and piece not in pieces:pieces.append(piece)
                new=usable_fragments(' '.join(pieces))[:12000]
            check()
            if digest(video)!=row['digest']:raise AnalysisDeferred('Arquivo alterado.')
            return store(q,row,new)
    except (AnalysisDeferred,BlockingIOError):
        return 'SMALL_ADIADO'

def writer_text(db,ident,sha,original):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='audio_refinement'").fetchone():return original
    row=db.execute("SELECT new_text FROM audio_refinement WHERE clip_id=? AND digest=? AND old_text=? AND state='READY'",(ident,sha,original)).fetchone()
    return row[0] if row else original
