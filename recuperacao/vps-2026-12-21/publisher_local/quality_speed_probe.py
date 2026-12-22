"""Compare local Whisper decoding profiles without touching the production queue."""
import contextlib
import fcntl
import tempfile
import time
from pathlib import Path
from publisher_local.queue_local import HOME,SOURCE,connect_source,clip_path,audio_render_busy,source_identity
from publisher_local.context_audio import MODEL,guarded_run,whisper_binary,ACTIVE
from publisher_local.metadata import usable_fragments

def main():
    binary=whisper_binary()
    if not binary or not MODEL.is_file():raise SystemExit('Whisper local indisponível.')
    with contextlib.closing(connect_source(SOURCE)) as db:
        for row in db.execute("SELECT * FROM clips ORDER BY ABS(score-99.6),created DESC"):
            try:video=clip_path(SOURCE,row['filename'])
            except ValueError:continue
            print('Streamer:',source_identity(db,row),'| Pontuação:',row['score'],flush=True)
            break
        else:raise SystemExit('Nenhum clipe disponível.')
    def check():
        if audio_render_busy(SOURCE):raise SystemExit('Renderização ativa; teste interrompido.')
        with contextlib.closing(connect_source(SOURCE)) as db:
            if db.execute('SELECT 1 FROM jobs WHERE state IN ('+','.join('?' for _ in ACTIVE)+') LIMIT 1',ACTIVE).fetchone():
                raise SystemExit('Motor ocupado. Execute o teste quando estiver ocioso.')
    check()
    with (HOME/'context.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise SystemExit('Outra análise de áudio está ativa.')
        with tempfile.TemporaryDirectory(prefix='speed-probe-',dir=HOME) as tmp:
            root=Path(tmp)
            wav=root/'sample.wav'
            guarded_run(['nice','-n','15','ffmpeg','-nostdin','-v','error','-ss','90','-i',str(video),'-map','0:a:0','-t','30','-ac','1','-ar','16000','-c:a','pcm_s16le',str(wav)],60,check)
            for name,threads,beam in [('Atual',2,2),('Leve',2,1),('Ocioso',4,1)]:
                prefix=root/name
                print('\nTestando:',name,flush=True)
                start=time.monotonic()
                guarded_run(['nice','-n','15',binary,'-m',str(MODEL),'-f',str(wav),'-l','pt','-t',str(threads),'-ng','-bs',str(beam),'-bo',str(beam),'-otxt','-of',str(prefix)],240,check)
                raw=prefix.with_suffix('.txt').read_text(encoding='utf-8').strip()
                print('TEMPO:',round(time.monotonic()-start,1),'s',flush=True)
                print('TEXTO:',raw[:1000],flush=True)
                print('TEXTO APROVEITÁVEL:',usable_fragments(raw)[:1000],flush=True)
    print('COMPARACAO_VELOCIDADE_OK — nenhum envio ou alteração na fila.',flush=True)
if __name__=='__main__':main()
