"""Read-only real clip visual benchmark; does not use publication queue or network."""
import time
from publisher_local.queue_local import SOURCE, HOME, connect_source, clip_path, source_identity, audio_render_busy
from publisher_local.context_audio import guarded_run
from publisher_local.visual_context import inspect_video

def main():
    db=connect_source(SOURCE)
    try:
        for row in db.execute("SELECT * FROM clips ORDER BY ABS(score-99.6), created DESC"):
            try:
                video=clip_path(SOURCE,row['filename'])
                break
            except ValueError:continue
        else:raise SystemExit('Nenhum clipe disponível.')
        print('Streamer:',source_identity(db,row))
        print('Pontuação:',row['score'])
    finally:db.close()
    def check():
        if audio_render_busy(SOURCE):raise SystemExit('Renderização ativa. Repita quando terminar.')
    start=time.monotonic()
    result=inspect_video(video,HOME,guarded_run,check,
        progress=lambda a,b:print(f'Imagem {a}/{b}',flush=True),
        tessdata=HOME/'models'/'tessdata')
    print('RESULTADO:',result)
    print('TEMPO:',round(time.monotonic()-start,1),'segundos')
if __name__=='__main__':main()
