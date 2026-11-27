"""Offline Portuguese audio context for existing clips, without re-encoding them."""
import argparse
import contextlib
import fcntl
import os
import shutil
import subprocess
import tempfile
import time
import wave
from pathlib import Path
from publisher_local.queue_local import Queue,HOME,SOURCE,clip_path,digest,connect_source,audio_render_busy
from core.heavy_work import available_ram_kb,heavy_work_slot
from publisher_local.metadata import context_map,meaningful,usable_segment,normalized,words,repetitive,clean,usable_fragments,source_transcript,reusable_transcript
from publisher_local.zernio_send import init_submissions

MODEL=HOME/'models'/'ggml-base.bin'
ACTIVE=('QUEUED','CONNECTING','CAPTURING','RECONNECTING','ANALYZING','RENDERING')

def idle(q):
    with contextlib.closing(connect_source(q.source)) as db:
        return not db.execute('SELECT 1 FROM jobs WHERE state IN ('+','.join('?' for _ in ACTIVE)+') LIMIT 1',ACTIVE).fetchone()

def audio_slot_available(q):
    return not audio_render_busy(q.source)

def decoding_profile(q):
    # Device benchmark: 4 threads / beam 1 was fastest while idle.
    # Keep the previously tested two-thread profile when capture is active.
    return ('4','1') if idle(q) else ('2','2')

def whisper_binary():
    local=HOME/'bin'/'whisper-cli'
    if local.is_file() and os.access(local,os.X_OK):return str(local)
    return shutil.which('whisper-cli')

class AnalysisDeferred(RuntimeError):
    pass

def guarded_run(cmd,timeout,check):
    def guarded_check():
        check()
        available=available_ram_kb()
        if available is None or available<2_500_000:
            raise AnalysisDeferred('RAM física baixa; análise adiada para priorizar o motor.')
    guarded_check()
    with heavy_work_slot(SOURCE/'heavy-work.lock',min_available_kb=2_500_000,check=guarded_check):
        with subprocess.Popen(cmd,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL) as child:
            deadline=time.monotonic()+timeout
            try:
                while child.poll() is None:
                    guarded_check()
                    if time.monotonic()>=deadline:raise subprocess.TimeoutExpired(cmd,timeout)
                    time.sleep(1)
                if child.returncode:raise subprocess.CalledProcessError(child.returncode,cmd)
                guarded_check()
            finally:
                if child.poll() is None:
                    child.terminate()
                    try:child.wait(timeout=3)
                    except subprocess.TimeoutExpired:child.kill();child.wait()
                import gc
                gc.collect()

def save_progress(q,row,done,total,phase):
    q.db.execute("""CREATE TABLE IF NOT EXISTS context_progress(
        clip_id TEXT PRIMARY KEY,digest TEXT NOT NULL,done_frames INTEGER NOT NULL,
        total_frames INTEGER NOT NULL,phase TEXT NOT NULL)""")
    q.db.execute("INSERT OR REPLACE INTO context_progress VALUES(?,?,?,?,?)",
                 (row['id'],row['digest'],done,total,phase))
    q.db.commit()

def init_blocks(q):
    q.db.execute("""CREATE TABLE IF NOT EXISTS context_blocks(
        clip_id TEXT NOT NULL,digest TEXT NOT NULL,block INTEGER NOT NULL,
        frames INTEGER NOT NULL,total INTEGER NOT NULL,text TEXT NOT NULL,
        PRIMARY KEY(clip_id,digest,block))""")
    q.db.commit()

def completed_blocks(q,row,total):
    init_blocks(q)
    return {r['block']:r for r in q.db.execute(
        'SELECT block,frames,text FROM context_blocks WHERE clip_id=? AND digest=? AND total=?',
        (row['id'],row['digest'],total))}

def save_block(q,row,index,frames,total,text):
    q.db.execute('INSERT OR REPLACE INTO context_blocks VALUES(?,?,?,?,?,?)',
                 (row['id'],row['digest'],index,frames,total,text))
    q.db.commit()

def analyze(q,ident,stop=None):
    init_submissions(q.db)
    def check():
        if stop is not None and stop():raise AnalysisDeferred('Análise pausada.')
        if not idle(q):raise AnalysisDeferred('Captura ativa; análise adiada para priorizar o motor.')
        if not audio_slot_available(q):raise AnalysisDeferred('Renderização de cortes ativa; análise adiada.')
        if q.db.execute('SELECT 1 FROM zernio_submissions WHERE clip_id=?',(ident,)).fetchone():
            raise AnalysisDeferred('Clipe já aprovado; análise adiada.')
        with contextlib.closing(connect_source(q.source)) as db:
            if not db.execute('SELECT 1 FROM clips WHERE id=?',(ident,)).fetchone():
                raise AnalysisDeferred('Clipe removido.')
    check()
    row=q.db.execute("SELECT * FROM clips WHERE id=? AND state IN ('REVIEW','READY')",(ident,)).fetchone()
    if not row:raise RuntimeError('Clipe fora da fila de revisão.')
    p=clip_path(q.source,row['filename'])
    if digest(p)!=row['digest']:raise RuntimeError('Arquivo alterado.')
    with (q.home/'context.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        original=source_transcript(q,ident)
        if reusable_transcript(original,row['duration']):
            check()
            context_map(q,[ident])
            q.db.execute('INSERT OR REPLACE INTO publication_transcripts VALUES(?,?,?)',(ident,row['digest'],original))
            q.db.commit()
            print('TRANSCRICAO_ORIGINAL_REUTILIZADA',ident,flush=True)
            return True
        binary=whisper_binary()
        if not binary or not MODEL.is_file():raise RuntimeError('Execute bash publisher_local/setup_context.sh primeiro.')
        init_blocks(q)
        prior=q.db.execute('SELECT 1 FROM context_blocks WHERE clip_id=? AND digest=? LIMIT 1',(ident,row['digest'])).fetchone()
        if not prior:save_progress(q,row,0,0,'EXTRACTING')
        with tempfile.TemporaryDirectory(prefix='context-',dir=q.home) as tmp:
            wav=Path(tmp)/'clip.wav';out=Path(tmp)/'transcript'
            guarded_run(['nice','-n','15','ffmpeg','-nostdin','-v','error','-threads','1','-i',str(p),'-map','0:a:0','-t','151','-ac','1','-ar','16000','-c:a','pcm_s16le',str(wav)],90,check)
            accepted=[]
            seen=set()
            with wave.open(str(wav),'rb') as audio:
                rate=audio.getframerate()
                index=0
                total=audio.getnframes()
                done=0
                blocks=completed_blocks(q,row,total)
                save_progress(q,row,sum(b['frames'] for b in blocks.values()),total,'TRANSCRIBING')
                while True:
                    frames=audio.readframes(rate*30)
                    if not frames:break
                    check()
                    index+=1
                    nframes=len(frames)//(audio.getsampwidth()*audio.getnchannels())
                    cached=blocks.get(index)
                    if cached and cached['frames']==nframes:
                        piece=cached['text']
                        fingerprint=' '.join(words(normalized(piece)))
                        if piece and fingerprint not in seen:
                            accepted.append(piece)
                            seen.add(fingerprint)
                        done+=nframes
                        continue
                    part=Path(tmp)/('part-%02d.wav'%index)
                    prefix=Path(tmp)/('text-%02d'%index)
                    with wave.open(str(part),'wb') as target:
                        target.setparams(audio.getparams())
                        target.writeframes(frames)
                    print('Analisando bloco',index,'de até 30 segundos...',flush=True)
                    threads,beam=decoding_profile(q)
                    guarded_run(['nice','-n','15',binary,'-m',str(MODEL),'-f',str(part),'-l','pt','-t',threads,'-ng','-bs',beam,'-bo',beam,'-otxt','-of',str(prefix)],360,check)
                    raw=prefix.with_suffix('.txt').read_text(encoding='utf-8').strip()
                    piece=usable_fragments(raw)
                    fingerprint=' '.join(words(normalized(piece)))
                    if piece and fingerprint not in seen:
                        accepted.append(piece)
                        seen.add(fingerprint)
                        print('Bloco aceito.',flush=True)
                    else:
                        piece=''
                        print('Bloco sem contexto suficiente ou repetitivo; descartado.',flush=True)
                    check()
                    save_block(q,row,index,nframes,total,piece)
                    done+=nframes
                    save_progress(q,row,done+sum(b['frames'] for i,b in blocks.items() if i>index),total,'TRANSCRIBING' if done<total else 'FINALIZING')
            text=usable_fragments('\n'.join(accepted))[:12000]
        if len(set(meaningful(original)))>len(set(meaningful(text))):text=original[:12000]
        check()
        if not text or len(set(meaningful(text)))<3:
            q.db.execute('DELETE FROM context_blocks WHERE clip_id=? AND digest=?',(ident,row['digest']))
            q.db.commit()
            print('CONTEXTO_INSUFICIENTE — revise o áudio manualmente; nenhuma descrição inventada.')
            return False
        check()
        if digest(p)!=row['digest']:raise RuntimeError('Arquivo mudou durante a análise.')
        context_map(q,[ident])
        q.db.execute('INSERT OR REPLACE INTO publication_transcripts(clip_id,digest,text) VALUES(?,?,?)',(ident,row['digest'],text))
        q.db.execute('DELETE FROM context_blocks WHERE clip_id=? AND digest=?',(ident,row['digest']))
        q.db.commit()
        result=context_map(q,[ident]).get(ident,{})
        print('CONTEXTO_ANALISADO' if result.get('context')=='transcript' else 'CONTEXTO_INSUFICIENTE',ident)
        print(result.get('caption','') if result.get('context')=='transcript' else 'Revise o vídeo e escreva a descrição manualmente.')
        return result.get('context')=='transcript'

def main():
    os.umask(0o077)
    p=argparse.ArgumentParser()
    p.add_argument('command',choices=['check','analyze','analyze-next'])
    p.add_argument('id',nargs='?')
    args=p.parse_args()
    if args.command=='check':
        print('Whisper:',whisper_binary() or 'não instalado')
        print('Modelo:', 'disponível' if MODEL.is_file() else 'não instalado')
        return
    q=Queue()
    try:
        ident=args.id
        if args.command=='analyze-next':
            init_submissions(q.db)
            q.scan()
            pending=[r['id'] for r in q.db.execute("""SELECT c.id FROM clips c
                WHERE c.state IN ('REVIEW','READY')
                AND NOT EXISTS (SELECT 1 FROM zernio_submissions s WHERE s.clip_id=c.id)
                ORDER BY c.created ASC,c.id ASC""")]
            contexts=context_map(q,pending)
            ident=next((i for i in pending if contexts.get(i,{}).get('context')!='transcript'),None)
            if not ident:print('Nenhum clipe pendente de análise.');return
        if not ident:raise SystemExit('Informe o ID do clipe.')
        analyze(q,ident)
    finally:q.db.close()
if __name__=='__main__':main()
