"""CortaLive resilient capture: reconnect without declaring a live dead after 95s."""
from __future__ import annotations
import json
import os
import random
from pathlib import Path
import subprocess
import sys
import time

ACTIVE=("QUEUED","CONNECTING","CAPTURING","RECONNECTING","ANALYZING","RENDERING")
STALL_SECONDS=115
END_CONFIRM_SECONDS=30
PROBE_TIMEOUT=30
def retry_delay(attempt):
    return min(60,4*(2**min(max(0,attempt-1),4)))

class EndConfirmation:
    """Require repeated positive evidence, never infer the end from network errors."""
    def __init__(self):
        self.first=None
        self.since=0.0

    def observe(self, evidence, now):
        if evidence is None:
            self.first=None
            self.since=0.0
            return False
        if evidence!=self.first:
            self.first=evidence
            self.since=now
            return False
        return now-self.since>=END_CONFIRM_SECONDS


def probe_broadcast(job,engine,jid):
    """A bounded, independent extractor check. Unknown is not offline."""
    try:
        linked=engine.qry(
            'SELECT cs.stream_id,cs.channel_url AS url,cs.platform,c.handle '
            'FROM channel_streams cs LEFT JOIN channels c ON c.id=cs.channel_id '
            'WHERE cs.job_id=? ORDER BY cs.detected_at DESC LIMIT 1',(jid,),True)
        channel=dict(linked) if linked else {'url':job['url'],'platform':job['platform']}
        if not channel.get('handle'):
            from urllib.parse import urlsplit
            channel['handle']=urlsplit(channel['url']).path.strip('/').split('/')[0]
        # Use a child process for a hard deadline even when a resolver hangs.
        program=(
            "import json,sys; from core.channel_monitor import YtDlpProvider; "
            "c=json.load(sys.stdin); r=YtDlpProvider().inspect(c); "
            "print(json.dumps({'online':r.get('online'),'stream_id':r.get('stream_id')}))"
        )
        result=subprocess.run([sys.executable,'-c',program],input=json.dumps(channel),
            text=True,capture_output=True,timeout=PROBE_TIMEOUT,
            cwd=str(Path(__file__).resolve().parent.parent))
        if result.returncode!=0:return None
        status=json.loads(result.stdout)
        if status.get('online') is False:return ('offline',)
        if status.get('online') is True:
            expected=channel.get('stream_id')
            actual=status.get('stream_id')
            if expected and actual and expected!=actual:return ('new_stream',actual)
    except Exception:
        # Resolver errors, invalid responses and network failures are inconclusive.
        pass
    return None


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
    all_seconds=0.0;failures=0;attempt=0;stopped=False;ended=False
    end_check=EndConfirmation()
    previous_indices=[int(p.name[11:]) for p in folder.glob('connection_*')
                      if p.is_dir() and p.name[11:].isdigit()]
    part_index=max(previous_indices,default=0)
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
            lastclip=e.render_automatic_candidates(jid,completed,centers,lastclip)
        for item in completed[:-90]:
            old=Path(item['path'])
            if old.exists():old.unlink(missing_ok=True)
        return True

    while True:
        if e.qry('SELECT stop FROM jobs WHERE id=?',(jid,),True)['stop']:
            stopped=True;break
        attempt+=1
        part_index+=1
        part=folder/f'connection_{part_index:02d}'
        part.mkdir(exist_ok=False)
        e.logjob(jid,'CONNECTING' if attempt==1 else 'RECONNECTING',
                 'Conectando à live' if attempt==1 else f'Reconectando à transmissão • tentativa {attempt}')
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
        if ingested:end_check.observe(None,time.monotonic())
        e.logjob(jid,'RECONNECTING',
                 'Conexão interrompida. Aguardando e tentando novamente automaticamente',
                 len(completed),round(all_seconds,1))
        if e.qry('SELECT stop FROM jobs WHERE id=?',(jid,),True)['stop']:
            stopped=True;break
        evidence=probe_broadcast(job,e,jid)
        if e.qry('SELECT stop FROM jobs WHERE id=?',(jid,),True)['stop']:
            stopped=True;break
        if end_check.observe(evidence,time.monotonic()):
            ended=True;break
        delay=min(60,retry_delay(failures if failures else 1)*random.uniform(0.85,1.15))
        end=time.monotonic()+delay
        while time.monotonic()<end:
            if e.qry('SELECT stop FROM jobs WHERE id=?',(jid,),True)['stop']:
                stopped=True;break
            time.sleep(1)
        if stopped:break

    # Finalize pending marks and high-confidence candidates from any recovered segment.
    if completed:
        try:e.render_pending_marks(jid,completed,final=True)
        except Exception as exc:(folder/'render.log').open('a').write(str(exc)+'\n')
        if all_seconds>=90 and not e.qry('SELECT id FROM clips WHERE job_id=?',(jid,)):
            lastclip=e.render_automatic_candidates(jid,completed,centers,lastclip,final=True)
    count=len(e.qry('SELECT id FROM clips WHERE job_id=?',(jid,)))
    if stopped:
        state='STOPPED';message=f'Parado por você • {count} cortes salvos'
    elif ended:
        state='DONE';message=f'Transmissão encerrada • {count} cortes salvos'
    else:
        raise RuntimeError('Captura saiu sem confirmação de término ou parada')
    e.logjob(jid,state,message,len(completed),round(all_seconds,1))
