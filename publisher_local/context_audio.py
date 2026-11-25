"""Offline Portuguese audio context for existing clips, without re-encoding them."""
import argparse
import contextlib
import fcntl
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from publisher_local.queue_local import Queue,HOME,clip_path,digest,connect_source
from publisher_local.metadata import context_map,meaningful
from publisher_local.zernio_send import init_submissions

MODEL=HOME/'models'/'ggml-base.bin'
ACTIVE=('QUEUED','CONNECTING','CAPTURING','RECONNECTING','ANALYZING','RENDERING')

def idle(q):
    with contextlib.closing(connect_source(q.source)) as db:
        return not db.execute('SELECT 1 FROM jobs WHERE state IN ('+','.join('?' for _ in ACTIVE)+') LIMIT 1',ACTIVE).fetchone()

def whisper_binary():
    local=HOME/'bin'/'whisper-cli'
    if local.is_file() and os.access(local,os.X_OK):return str(local)
    return shutil.which('whisper-cli')

def analyze(q,ident):
    binary=whisper_binary()
    if not binary or not MODEL.is_file():raise RuntimeError('Execute bash publisher_local/setup_context.sh primeiro.')
    if not idle(q):raise RuntimeError('Motor ocupado. A análise de áudio espera repouso para preservar a captura.')
    row=q.db.execute("SELECT * FROM clips WHERE id=? AND state IN ('REVIEW','READY')",(ident,)).fetchone()
    if not row:raise RuntimeError('Clipe fora da fila de revisão.')
    p=clip_path(q.source,row['filename'])
    if digest(p)!=row['digest']:raise RuntimeError('Arquivo alterado.')
    with (q.home/'context.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        with tempfile.TemporaryDirectory(prefix='context-',dir=q.home) as tmp:
            wav=Path(tmp)/'clip.wav';out=Path(tmp)/'transcript'
            subprocess.run(['nice','-n','15','ffmpeg','-nostdin','-v','error','-i',str(p),'-map','0:a:0','-t','151','-ac','1','-ar','16000','-c:a','pcm_s16le',str(wav)],check=True,timeout=90)
            if not idle(q):raise RuntimeError('Motor voltou a trabalhar. Análise adiada.')
            subprocess.run(['nice','-n','15',binary,'-m',str(MODEL),'-f',str(wav),'-l','pt','-t','2','-ng','-otxt','-of',str(out)],check=True,timeout=900,stdout=subprocess.DEVNULL)
            text=out.with_suffix('.txt').read_text(encoding='utf-8').strip()[:12000]
        if len(meaningful(text))<5:raise RuntimeError('Áudio sem fala reconhecível. Revise manualmente.')
        if digest(p)!=row['digest']:raise RuntimeError('Arquivo mudou durante a análise.')
        context_map(q,[ident])
        q.db.execute('INSERT OR REPLACE INTO publication_transcripts(clip_id,digest,text) VALUES(?,?,?)',(ident,row['digest'],text))
        q.db.commit()
        print('CONTEXTO_ANALISADO',ident)
        print(context_map(q,[ident]).get(ident,{}).get('caption',''))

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
                ORDER BY c.score DESC,c.created ASC""")]
            contexts=context_map(q,pending)
            ident=next((i for i in pending if contexts.get(i,{}).get('context')!='transcript'),None)
            if not ident:print('Nenhum clipe pendente de análise.');return
        if not ident:raise SystemExit('Informe o ID do clipe.')
        analyze(q,ident)
    finally:q.db.close()
if __name__=='__main__':main()
