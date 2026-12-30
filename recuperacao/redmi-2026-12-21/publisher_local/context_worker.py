"""Separate audio-only context worker. Never uploads, approves or publishes."""
import argparse
import contextlib
import fcntl
import os
import sqlite3
import subprocess
import time
from publisher_local.queue_local import Queue,connect_source
from publisher_local.context_audio import analyze,idle,audio_slot_available,AnalysisDeferred,whisper_binary,MODEL
from publisher_local.metadata import repetitive,meaningful
from publisher_local.zernio_send import init_submissions
from publisher_local import visual_context as vision

POLL=15
MAX_ATTEMPTS=3

def init(q):
    init_submissions(q.db)
    q.db.executescript("""
        CREATE TABLE IF NOT EXISTS publication_transcripts(clip_id TEXT PRIMARY KEY,digest TEXT NOT NULL,text TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS context_work(clip_id TEXT PRIMARY KEY,digest TEXT NOT NULL,state TEXT NOT NULL,
            attempts INTEGER NOT NULL,retry_at REAL NOT NULL,updated REAL NOT NULL);
    """)
    q.db.commit()
    vision.init_visual(q)

def stopped(q):
    return (q.home/'context.stop').exists()

def source_ids(q):
    # A successful read is required; never treat a DB error as an empty source.
    with contextlib.closing(connect_source(q.source)) as db:
        return {r[0] for r in db.execute('SELECT id FROM clips')}

def select(q,now,visible_ids=None):
    for r in q.db.execute("""SELECT c.id,c.digest,t.text,w.state,w.attempts,w.retry_at
        FROM clips c
        LEFT JOIN publication_transcripts t ON t.clip_id=c.id AND t.digest=c.digest
        LEFT JOIN context_work w ON w.clip_id=c.id AND w.digest=c.digest
        WHERE c.state IN ('REVIEW','READY')
        AND NOT EXISTS (SELECT 1 FROM zernio_submissions s WHERE s.clip_id=c.id)
        ORDER BY c.created ASC,c.id ASC"""):
        # Old deletions may leave publisher rows behind. Keep their records for
        # deduplication, but never let invisible entries block the live queue.
        if visible_ids is not None and r['id'] not in visible_ids:continue
        if not r['state'] and r['text'] and not repetitive(r['text']) and len(set(meaningful(r['text'])))>=4:continue
        if r['state'] in ('DONE','MANUAL','FAILED'):continue
        if r['retry_at'] is not None and r['retry_at']>now:continue
        return r
    return None

def record(q,row,state,attempts,retry_at,now):
    q.db.execute("""INSERT OR REPLACE INTO context_work VALUES(?,?,?,?,?,?)""",
                 (row['id'],row['digest'],state,attempts,retry_at,now))
    q.db.commit()

def retry_old_empty_results(q):
    # One migration only, for unapproved clips with no saved usable speech.
    with q.db:
        if q.db.execute("SELECT 1 FROM settings WHERE key='audio_revision_3'").fetchone():return
        q.db.execute("""DELETE FROM context_work WHERE state='MANUAL'
            AND EXISTS(SELECT 1 FROM clips c WHERE c.id=context_work.clip_id
                AND c.digest=context_work.digest AND c.state IN ('REVIEW','READY'))
            AND NOT EXISTS(SELECT 1 FROM zernio_submissions s WHERE s.clip_id=context_work.clip_id)
            AND NOT EXISTS(SELECT 1 FROM publication_transcripts t WHERE t.clip_id=context_work.clip_id
                AND t.digest=context_work.digest AND trim(t.text)<>'')""")
        q.db.execute("INSERT INTO settings(key,value) VALUES('audio_revision_3','1')")

def analyze_with_visual(q,row):
    from publisher_local.context_audio import guarded_run,save_progress
    from publisher_local.queue_local import clip_path,digest,connect_source
    from publisher_local.safe_caption import conservative_caption
    import contextlib
    previous=vision.visual_row(q,row)
    if previous and previous['state']=='DONE':
        return bool(previous['audio_result'] or previous['title'])
    if previous:
        result=bool(previous['audio_result'])
    else:
        result=analyze(q,row['id'],stop=lambda:stopped(q))
    if not vision.available(q):
        if previous:raise RuntimeError('Modelo visual indisponível durante análise pendente.')
        return result
    cached=q.db.execute('SELECT text FROM publication_transcripts WHERE clip_id=? AND digest=?',(row['id'],row['digest'])).fetchone()
    clip=q.db.execute('SELECT * FROM clips WHERE id=?',(row['id'],)).fetchone()
    if not clip:raise AnalysisDeferred('Clipe removido.')
    if not previous and cached:
        try:conservative_caption(clip['source_name'],cached['text'])
        except ValueError:pass
        else:
            vision.save_visual(q,row,'DONE',result)
            return result
    def check():
        if stopped(q) or not idle(q) or not audio_slot_available(q):raise AnalysisDeferred('Análise visual adiada para priorizar o motor.')
        if q.db.execute('SELECT 1 FROM zernio_submissions WHERE clip_id=?',(row['id'],)).fetchone():raise AnalysisDeferred('Clipe já aprovado.')
        with contextlib.closing(connect_source(q.source)) as db:
            if not db.execute('SELECT 1 FROM clips WHERE id=?',(row['id'],)).fetchone():raise AnalysisDeferred('Clipe removido.')
    check()
    p=clip_path(q.source,clip['filename'])
    if digest(p)!=row['digest']:raise RuntimeError('Arquivo alterado.')
    vision.save_visual(q,row,'PENDING',result)
    save_progress(q,row,0,0,'VISUAL')
    found=vision.inspect_video(p,q.home,guarded_run,check,
        progress=lambda done,total:save_progress(q,row,done,total,'VISUAL'),tessdata=vision.model_dir(q))
    check()
    if digest(p)!=row['digest']:raise RuntimeError('Arquivo alterado.')
    vision.save_visual(q,row,'DONE',result,found)
    return bool(result or found)

def migrate_visual(q):
    if not vision.available(q):return
    if q.db.execute("SELECT 1 FROM settings WHERE key='visual_revision_1'").fetchone():return
    from publisher_local.safe_caption import conservative_caption
    rows=q.db.execute("""SELECT c.id,c.digest,c.source_name,t.text,w.state,w.attempts
        FROM clips c JOIN context_work w ON w.clip_id=c.id AND w.digest=c.digest
        LEFT JOIN publication_transcripts t ON t.clip_id=c.id AND t.digest=c.digest
        WHERE c.state IN ('REVIEW','READY') AND w.state IN ('MANUAL','DONE')
        AND NOT EXISTS (SELECT 1 FROM zernio_submissions s WHERE s.clip_id=c.id)
        AND NOT EXISTS (SELECT 1 FROM context_visual v WHERE v.clip_id=c.id AND v.digest=c.digest)""").fetchall()
    for row in rows:
        try:conservative_caption(row['source_name'],row['text'] or '')
        except ValueError:pass
        else:continue
        with q.db:
            q.db.execute("INSERT OR REPLACE INTO context_visual VALUES(?,?,?,?,'','','')",(row['id'],row['digest'],'PENDING',int(row['state']=='DONE')))
            q.db.execute("UPDATE context_work SET state='DEFERRED',attempts=0,retry_at=0,updated=? WHERE clip_id=? AND digest=?",(time.time(),row['id'],row['digest']))
    q.db.execute("INSERT OR REPLACE INTO settings VALUES('visual_revision_1','1')")
    q.db.commit()

def visual_backfill(q,visible_ids):
    """Rescan one unapproved clip per idle cycle; never reset audio work."""
    from publisher_local.context_audio import guarded_run
    from publisher_local.queue_local import clip_path,digest
    if not vision.available(q):return 'VISUAL_INDISPONIVEL'
    if not idle(q) or not audio_slot_available(q):return 'VISUAL_AGUARDANDO'
    q.db.execute("""CREATE TABLE IF NOT EXISTS visual_revision2(
        clip_id TEXT PRIMARY KEY,digest TEXT NOT NULL)""")
    q.db.commit()
    rows=q.db.execute("""SELECT c.id,c.digest,c.filename,w.state
        FROM clips c JOIN context_work w ON w.clip_id=c.id AND w.digest=c.digest
        WHERE c.state IN ('REVIEW','READY') AND w.state IN ('DONE','MANUAL')
        AND NOT EXISTS(SELECT 1 FROM zernio_submissions s WHERE s.clip_id=c.id)
        AND NOT EXISTS(SELECT 1 FROM visual_revision2 v WHERE v.clip_id=c.id AND v.digest=c.digest)
        ORDER BY c.created DESC,c.id""").fetchall()
    row=next((r for r in rows if r['id'] in visible_ids),None)
    if not row:return 'VISUAL_SEM_PENDENCIAS'
    def check():
        if stopped(q) or not idle(q) or not audio_slot_available(q):raise AnalysisDeferred('Visual adiado.')
        if not q.db.execute("SELECT 1 FROM clips WHERE id=? AND digest=? AND state IN ('REVIEW','READY')",(row['id'],row['digest'])).fetchone():raise AnalysisDeferred('Clipe indisponível.')
        if q.db.execute('SELECT 1 FROM zernio_submissions WHERE clip_id=?',(row['id'],)).fetchone():raise AnalysisDeferred('Clipe aprovado.')
        with contextlib.closing(connect_source(q.source)) as db:
            if not db.execute('SELECT 1 FROM clips WHERE id=?',(row['id'],)).fetchone():raise AnalysisDeferred('Clipe removido.')
    try:
        with (q.home/'context.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            check()
            p=clip_path(q.source,row['filename'])
            if digest(p)!=row['digest']:raise AnalysisDeferred('Arquivo alterado.')
            print('VISUAL COMPLETO —',row['id'],flush=True)
            found=vision.inspect_video(p,q.home,guarded_run,check,tessdata=vision.model_dir(q),full=True)
            check()
            if digest(p)!=row['digest']:raise AnalysisDeferred('Arquivo alterado.')
            existing=vision.visual_row(q,row)
            with q.db:
                check()
                if found and (not existing or not existing['title'] or found['tag']=='#Encontro'):
                    q.db.execute('INSERT OR REPLACE INTO context_visual VALUES(?,?,?,?,?,?,?)',
                        (row['id'],row['digest'],'DONE',int(row['state']=='DONE'),found['title'],found['tag'],found['evidence']))
                q.db.execute('INSERT OR REPLACE INTO visual_revision2 VALUES(?,?)',(row['id'],row['digest']))
            return 'VISUAL_CONTEXTO_PRONTO' if found else 'VISUAL_SEM_EVIDENCIA'
    except (AnalysisDeferred,BlockingIOError):return 'VISUAL_AGUARDANDO'
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as e:
        print('VISUAL falhou:',type(e).__name__,flush=True)
        # Do not retry the same corrupt file every 15 seconds.
        with q.db:q.db.execute('INSERT OR REPLACE INTO visual_revision2 VALUES(?,?)',(row['id'],row['digest']))
        return 'VISUAL_FALHOU'

def hybrid_owned_ids(q):
    """Do not duplicate VPS-owned analysis on the RAM-constrained local device."""
    from publisher_local.hybrid_client import load_config
    cfg=load_config(q.home)
    if cfg.get('enabled') is not True or cfg.get('media_consent') is not True:return set()
    try:
        return {r[0] for r in q.db.execute("SELECT h.clip_id FROM hybrid_current h JOIN hybrid_events e ON e.event_id=h.event_id WHERE e.action='ANALYZE' AND e.state IN ('PENDING','RETRY','IN_FLIGHT','SENT','DONE')")}
    except sqlite3.Error:return set()


def tick(q,now=None):
    now=time.time() if now is None else now
    if stopped(q):return 'PAUSADO'
    local_only=(q.home/'local-preparation-only').exists()
    if not local_only:
        try:
            from publisher_local.performance import collect
            n=collect(q,now)
            if n:print('TIKTOK_METRICS',n,flush=True)
        except Exception as exc:print('TIKTOK_METRICS_RETRY',type(exc).__name__,flush=True)
    q.scan()
    migrate_visual(q)
    retry_old_empty_results(q)
    gemini=None
    if local_only:
        try:
            from publisher_local.vps_transcript import tick as vps_transcript_tick
            reused=vps_transcript_tick(q,now)
            if reused:print('VPS_TRANSCRIPTS_REUSED',reused,flush=True)
        except (OSError,ValueError,TypeError,sqlite3.Error):pass
    if not local_only:
        try:
            from publisher_local.hybrid_sync_worker import sync_once as hybrid_tick
            hybrid=hybrid_tick(q,now=now)
        except (OSError,sqlite3.Error,ValueError):
            hybrid='HYBRID_RETRY_QUEUED'
        from publisher_local.gemini_worker import tick as gemini_tick
        gemini=gemini_tick(q,now)
    if gemini in ('GEMINI_VIDEO_ENVIADO','GEMINI_VIDEO_RECUPERADO','GEMINI_VIDEO_PRONTO',
                  'GEMINI_ANALISE_PRONTA','GEMINI_LIMPEZA','GEMINI_REVISAO_COMPLEMENTAR','GEMINI_REVISAO_ENCERRADA'):
        return gemini
    if not audio_slot_available(q):return gemini or 'AGUARDANDO_RENDERIZACAO'
    visible_ids=source_ids(q) if local_only else source_ids(q)-hybrid_owned_ids(q)
    row=select(q,now,visible_ids)
    if not row:
        if (q.home/'visual.full.auto').is_file():
            outcome=visual_backfill(q,visible_ids)
            if outcome not in ('VISUAL_SEM_PENDENCIAS','VISUAL_INDISPONIVEL','VISUAL_AGUARDANDO'):return outcome
        pilot=q.home/'whisper.small.pilot'
        if (q.home/'writer.auto').is_file() and pilot.is_file():
            from publisher_local.refine_audio import tick as refine
            outcome=refine(q,visible_ids)
            if outcome in ('SMALL_CONTEXTO_PRONTO','SMALL_CONTEXTO_INSUFICIENTE','SEM_PENDENCIAS'):
                pilot.unlink(missing_ok=True)
            if outcome!='SEM_PENDENCIAS':return outcome
        if (q.home/'writer.auto').is_file():
            from publisher_local.local_writer import auto_tick
            outcome=auto_tick(q,visible_ids)
            if outcome!='SEM_PENDENCIAS':return outcome
        return gemini or 'SEM_PENDENCIAS'
    from publisher_local.metadata import source_transcript,reusable_transcript
    # Reuse available engine speech even if the local model is absent.
    pending_visual=vision.visual_row(q,row)
    if not pending_visual and (not whisper_binary() or not MODEL.is_file()):
        duration=q.db.execute('SELECT duration FROM clips WHERE id=?',(row['id'],)).fetchone()[0]
        if not reusable_transcript(source_transcript(q,row['id']),duration):
            return gemini or 'WHISPER_AUSENTE'
    attempts=row['attempts'] or 0
    has_blocks=q.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='context_blocks'").fetchone()
    resume=has_blocks and q.db.execute('SELECT 1 FROM context_blocks WHERE clip_id=? AND digest=? LIMIT 1',(row['id'],row['digest'])).fetchone()
    if not resume and q.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='context_progress'").fetchone():
        q.db.execute('DELETE FROM context_progress WHERE clip_id=?',(row['id'],))
        q.db.commit()
    record(q,row,'RUNNING',attempts,now+POLL,now)
    try:
        result=analyze_with_visual(q,row)
    except (AnalysisDeferred,BlockingIOError) as e:
        reason='Outro processo mantém o bloqueio de áudio.' if isinstance(e,BlockingIOError) else str(e) or 'Análise temporariamente indisponível.'
        print('Análise adiada:',row['id'],reason,flush=True)
        record(q,row,'DEFERRED',attempts,time.time()+POLL,now)
        return 'ANALISE_ADIADA'
    except (OSError,ValueError,RuntimeError,sqlite3.Error,subprocess.SubprocessError) as e:
        attempts+=1
        record(q,row,'FAILED' if attempts>=MAX_ATTEMPTS else 'RETRY',attempts,now+300*attempts,now)
        print('Falha de análise:',type(e).__name__,flush=True)
        return 'ANALISE_FALHOU'
    record(q,row,'DONE' if result else 'MANUAL',attempts,0,now)
    return 'CONTEXTO_PRONTO' if result else 'REVISAO_MANUAL'

def show(q):
    with (q.home/'context-worker.lock').open('a') as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            running=False
        except BlockingIOError:running=True
    print('ANALISE_AUTOMATICA:', 'ATIVA' if running and not stopped(q) else 'ENCERRANDO' if running else 'PARADA')
    print('Motor ocioso:',idle(q))
    print('Análise permitida:',audio_slot_available(q))
    print('Resultados:',dict(q.db.execute('SELECT state,count(*) FROM context_work GROUP BY state').fetchall()))
    visible=source_ids(q)
    candidates=q.db.execute("SELECT c.id,c.state,c.score,w.state AS work FROM clips c LEFT JOIN context_work w ON c.id=w.clip_id AND c.digest=w.digest WHERE c.state IN ('REVIEW','READY') AND NOT EXISTS (SELECT 1 FROM zernio_submissions s WHERE s.clip_id=c.id) ORDER BY c.created,c.id").fetchall()
    print('Clipes antigos ignorados:',sum(r['id'] not in visible for r in candidates))
    for r in candidates:
        if r['id'] in visible:print('Clipe atual:',r['id'],r['score'],r['work'] or 'PENDING')

def main():
    os.umask(0o077)
    p=argparse.ArgumentParser()
    p.add_argument('command',choices=['run','once','status'])
    a=p.parse_args()
    q=Queue()
    try:
        init(q)
        if a.command=='status':show(q);return
        with (q.home/'context-worker.lock').open('a') as lock:
            try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:print('Analisador já está em execução.');return
            while not stopped(q):
                result=None
                try:
                    result=tick(q)
                    print(time.strftime('%Y-%m-%d %H:%M:%S'),result,flush=True)
                except Exception as e:print('Analisador aguardando:',type(e).__name__,flush=True)
                if a.command=='once':return
                for _ in range(2 if result in ('CONTEXTO_PRONTO','REVISAO_MANUAL') else POLL):
                    if stopped(q):return
                    time.sleep(1)
    finally:q.db.close()
if __name__=='__main__':main()
