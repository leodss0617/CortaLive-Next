"""Real end-to-end context benchmark, with a disposable publication database."""
import fcntl
import tempfile
import time
from pathlib import Path
from unittest.mock import patch
from publisher_local.queue_local import HOME,SOURCE,Queue,connect_source,clip_path,source_identity,digest,audio_render_busy
from publisher_local import context_worker as worker,ui_api

def main():
    with connect_source(SOURCE) as db:
        for item in db.execute("SELECT * FROM clips ORDER BY ABS(score-99.6),created DESC"):
            try:video=clip_path(SOURCE,item['filename'])
            except ValueError:continue
            row=dict(item);name=source_identity(db,row);break
        else:raise SystemExit('Nenhum clipe disponível.')
    if audio_render_busy(SOURCE):raise SystemExit('Renderização ativa. Repita quando terminar.')
    print('Streamer:',name,flush=True)
    print('Pontuação:',row['score'],flush=True)
    with (HOME/'context.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise SystemExit('Já existe análise de áudio ativa. Repita quando terminar.')
        with tempfile.TemporaryDirectory(prefix='quality-full-',dir=HOME) as tmp:
            home=Path(tmp)
            (home/'models').symlink_to(HOME/'models',target_is_directory=True)
            q=Queue(home,SOURCE)
            try:
                worker.init(q)
                sha=digest(video)
                q.db.execute("INSERT INTO clips(id,filename,digest,score,duration,caption,created,source_name) VALUES(?,?,?,?,?,?,?,?)",
                    (row['id'],row['filename'],sha,row['score'],row['duration'],row['title'] or '',row['created'],name))
                q.db.commit()
                selected=worker.select(q,time.time())
                worker.record(q,selected,'RUNNING',0,0,time.time())
                start=time.monotonic()
                result=worker.analyze_with_visual(q,selected)
                worker.record(q,selected,'DONE' if result else 'MANUAL',0,0,time.time())
                with patch.object(ui_api,'Queue',lambda:Queue(home,SOURCE)),patch.object(ui_api,'HOME',home):
                    item=ui_api.listing()['clips'][0]
                print('TÍTULO E HASHTAGS:',item.get('caption',''),flush=True)
                print('EVIDÊNCIA:',item.get('excerpt',''),flush=True)
                print('FONTE:',item.get('context'),flush=True)
                print('PROGRESSO:',item.get('analysis_percent'),flush=True)
                print('AGENDAMENTO LIBERADO:',item.get('audio_ready'),flush=True)
                print('TEMPO TOTAL:',round(time.monotonic()-start,1),'segundos',flush=True)
                assert q.db.execute('SELECT count(*) FROM zernio_submissions').fetchone()[0]==0
                assert digest(video)==sha
                if not name or not item.get('caption') or item.get('analysis_percent')!=100 or not item.get('audio_ready') or item.get('context') not in ('conservative','short_speech','visual'):
                    raise SystemExit('QUALIDADE NÃO CONFIRMADA — nenhum arquivo original alterado.')
                print('QUALIDADE_INTEGRADA_OK — nenhum envio realizado.',flush=True)
            finally:q.db.close()
if __name__=='__main__':main()
