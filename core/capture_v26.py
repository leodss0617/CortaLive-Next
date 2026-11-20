"""CortaLive resilient capture: reconnect without declaring a live dead after 95s."""
from __future__ import annotations
import os
from pathlib import Path
import subprocess
import sys
import time

ACTIVE=("QUEUED","CONNECTING","CAPTURING","RECONNECTING","ANALYZING","RENDERING")
MAX_RETRIES=10
STALL_SECONDS=115
def retry_delay(attempt):
    return min(60,4*(2**min(max(0,attempt-1),4)))

def changed_files(paths,previous):
    """Partial TS growth counts as live progress, not just finalized segments."""
    snapshot=tuple((str(p),p.stat().st_size) for p in paths if p.exists())
    return (snapshot!=previous),snapshot

def close_process(proc,seconds=5):
    if proc is None:return
    try:
        if proc.poll() is None:
            proc.terminate()
            try:proc.wait(timeout=seconds)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2)
    except (OSError,subprocess.TimeoutExpired):pass

def run_capture(jid,engine):
    e=engine
    job=e.qry('SELECT * FROM jobs WHERE id=?',(jid,),True)
    folder=e.DATA/'sessions'/jid;folder.mkdir(parents=True,exist_ok=True)
    history=[];completed=[];centers=set();lastclip=-999
    all_seconds=0.0;last_error='';failures=0;attempt=0;stopped=False
    def ingest(path):
        nonlocal all_seconds,lastclip
        if str(path) in {x['path'] for x in completed} or not path.exists():return False
        if path.stat().st_size<5000:return False
        score,dur=e.score_segment(path,history)
        if dur<3:return False
        completed.append({'path':str(path),'score':score,'dur':dur})
        all_seconds+=dur
        e.logjob(jid,'CAPTURING',f'Gravando live • {int(all_seconds)}s recebidos',
                 len(completed),round(all_seconds,1))
        before=len(e.qry('SELECT id FROM marks WHERE job_id=? AND status="done"',(jid,)))
        e.render_pending_marks(jid,completed)
        after=len(e.qry('SELECT id FROM marks WHERE job_id=? AND status="done"',(jid,)))
        if after>before:lastclip=all_seconds
        if len(completed)>=3:
            center=len(completed)-2
            item=completed[center]
            if (center not in centers and all_seconds-lastclip>=95 and
                item['score']>=e.MIN_AUTO_SCORE and not e.qry(
                    'SELECT id FROM marks WHERE job_id=? AND status="pending"',(jid,))):
                centers.add(center)
                try:
                    e.logjob(jid,'ANALYZING','Editando momento contextualizado')
                    group=completed[center-1:center+2]
                    out=e.render_clip(jid,[Path(x['path']) for x in group],
                                      item['score'],offset=5,seconds=48)
                    if out:lastclip=all_seconds
                except Exception as exc:
                    (folder/'render.log').open('a',encoding='utf-8').write(str(exc)+'\n')
                finally:
                    e.logjob(jid,'CAPTURING',f'Gravando live • {len(completed)} blocos',
                             len(completed),round(all_seconds,1))
        for item in completed[:-34]:
            old=Path(item['path'])
            if old.exists():old.unlink(missing_ok=True)
        return True

    while attempt<MAX_RETRIES:
        if e.qry('SELECT stop FROM jobs WHERE id=?',(jid,),True)['stop']:
            stopped=True;break
        attempt+=1
        part=folder/f'connection_{attempt:02d}'
        part.mkdir(exist_ok=True)
        e.logjob(jid,'CONNECTING' if attempt==1 else 'RECONNECTING',
                 'Conectando à live' if attempt==1 else f'Reconectando à transmissão • tentativa {attempt}/{MAX_RETRIES}')
        src=encoder=None
        ingested=0;why='sem dados';log=None
        try:
            ref,piped=e.find_source(job['url'])
            log=(part/'capture.log').open('ab')
            if piped:
                src=subprocess.Popen(ref,stdout=subprocess.PIPE,stderr=log)
                inp=['-i','pipe:0']
                stdin=src.stdout
            else:
                # Refresh source URL at *every* attempt, important for expiring Kick HLS URLs.
                network_opts=(['-rw_timeout','45000000','-reconnect','1',
                               '-reconnect_streamed','1','-reconnect_at_eof','1',
                               '-reconnect_delay_max','6'] if ref.startswith(('http://','https://')) else [])
                inp=network_opts+['-i',ref]
                stdin=None
            command=['ffmpeg','-hide_banner','-loglevel','error','-nostdin','-y']+inp+[
                     '-map','0:v:0','-map','0:a:0?','-c','copy',
                     '-f','segment','-segment_time','20','-segment_list',
                     str(part/'segments.csv'),'-segment_list_type','csv',
                     '-reset_timestamps','1',str(part/'seg_%06d.ts')]
            encoder=subprocess.Popen(command,stdin=stdin,stdout=subprocess.DEVNULL,stderr=log)
            if src and src.stdout:src.stdout.close()
            last_bytes=time.monotonic();snapshot=()
            while True:
                if e.qry('SELECT stop FROM jobs WHERE id=?',(jid,),True)['stop']:
                    stopped=True;why='parado pelo usuário';break
                segments=sorted(part.glob('seg_*.ts'))
                updated,snapshot=changed_files(segments,snapshot)
                if updated:last_bytes=time.monotonic()
                for seg in segments[:-1]:
                    if ingest(seg):ingested+=1
                if encoder.poll() is not None:
                    why=f'captura interrompida (FFmpeg retornou {encoder.returncode})'
                    break
                if src and src.poll() is not None and encoder.poll() is None:
                    # FFmpeg may need a few seconds to flush and close the last segment.
                    why='fonte de vídeo desconectada'
                    if time.monotonic()-last_bytes>15:break
                if time.monotonic()-last_bytes>STALL_SECONDS:
                    why='nenhum dado novo na transmissão'
                    break
                time.sleep(2)
        except Exception as exc:
            why=str(exc)[:160]
        finally:
            close_process(encoder)
            close_process(src)
            if log:log.close()
            for segment in sorted(part.glob('seg_*.ts')):
                try:
                    if ingest(segment):ingested+=1
                except Exception as exc:
                    (part/'read_errors.log').open('a').write(str(exc)+'\n')
        if stopped:break
        if ingested:
            failures=0
        else:
            failures+=1
        last_error=why
        # Only stop on repeated *actual* failures; one HLS interruption is recoverable.
        if failures>=6:
            break
        if attempt>=MAX_RETRIES:break
        e.logjob(jid,'RECONNECTING',
                 f'Conexão perdida; aguardando e tentando novamente ({attempt}/{MAX_RETRIES})',
                 len(completed),round(all_seconds,1))
        end=time.monotonic()+retry_delay(failures if failures else 1)
        while time.monotonic()<end:
            if e.qry('SELECT stop FROM jobs WHERE id=?',(jid,),True)['stop']:
                stopped=True;break
            time.sleep(1)
        if stopped:break

    # Finalize pending marks and high-confidence candidates from any recovered segment.
    if completed:
        try:e.render_pending_marks(jid,completed,final=True)
        except Exception as exc:(folder/'render.log').open('a').write(str(exc)+'\n')
        if (all_seconds>=12 and not e.qry('SELECT id FROM clips WHERE job_id=?',(jid,))):
            choice=max(enumerate(completed),key=lambda v:v[1]['score'])
            index,strongest=choice
            if strongest['score']>=e.MIN_AUTO_SCORE:
                try:
                    chunk=completed[max(0,index-1):min(len(completed),index+2)]
                    e.render_clip(jid,[Path(x['path']) for x in chunk],
                                  strongest['score'],offset=0,seconds=50)
                except Exception as exc:(folder/'render.log').open('a').write(str(exc)+'\n')
    count=len(e.qry('SELECT id FROM clips WHERE job_id=?',(jid,)))
    if stopped:
        state='STOPPED';message=f'Parado por você • {count} cortes salvos'
    elif completed and failures<6:
        state='DONE';message=f'Captura finalizada • {count} cortes salvos'
    else:
        state='FAILED'
        message=f'Não foi possível retomar a transmissão após {attempt} tentativas: {last_error[:115]}'
        (folder/'error.txt').write_text(message,encoding='utf-8')
    e.logjob(jid,state,message,len(completed),round(all_seconds,1))
