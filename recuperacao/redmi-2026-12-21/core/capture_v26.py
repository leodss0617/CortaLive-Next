"""Continuous live capture with explicit end confirmation and durable segment offsets."""
from __future__ import annotations
import json
import math
import os
import random
import shutil
import sqlite3
from pathlib import Path
import subprocess
import sys
import time

ACTIVE=("QUEUED","CONNECTING","CAPTURING","RECONNECTING","ANALYZING","RENDERING","PAUSING")
STALL_SECONDS=45
PROGRESS_STALE_SECONDS=18
END_CONFIRM_SECONDS=12
PROBE_TIMEOUT=12
def retry_delay(attempt):
    return min(25,3*(2**min(max(0,attempt-1),4)))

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
        if not isinstance(status,dict):return None
        if status.get('online') is False:return ('offline',)
        if status.get('online') is True:
            expected=channel.get('stream_id')
            actual=status.get('stream_id')
            if expected and actual and expected!=actual:return ('new_stream',actual)
    except Exception:
        # Resolver errors, invalid responses and network failures are inconclusive.
        pass
    return None


def segment_order(path):
    """Numeric connection ordering (connection_100 follows connection_99)."""
    p=Path(path)
    try:return (int(p.parent.name.removeprefix('connection_')),int(p.stem.removeprefix('seg_')))
    except ValueError:return (0,0)


def restore_timeline(folder,engine,job,reconcile=False):
    """Preserve known offsets, including pruned segments. Never invent a playable gap."""
    folder=Path(folder)
    ledger=folder/'capture-timeline.json'
    if ledger.exists():
        records=json.loads(ledger.read_text(encoding='utf-8'))
        if not isinstance(records,list):raise ValueError('Histórico de captura inválido')
        for item in records:
            p=Path(item['path'])
            if not p.is_relative_to(folder) or not math.isfinite(float(item['dur'])) or float(item['dur'])<=0:
                raise ValueError('Histórico de captura inválido')
        if reconcile:
            known={item['path'] for item in records}
            last=max((segment_order(item['path']) for item in records),default=(0,0))
            for p in sorted(folder.glob('connection_*/seg_*.ts'),key=segment_order):
                if str(p) in known or segment_order(p)<=last:continue
                try:duration=engine.check_media(p)
                except Exception:continue
                if duration>=3 and math.isfinite(duration):
                    records.append({'path':str(p),'dur':duration,'score':0,
                                    'connection':p.parent.name,'received_at':p.stat().st_mtime})
        return records
    # Legacy captures only have the aggregate DB duration and retained media.
    records=[]
    for p in sorted(folder.glob('connection_*/seg_*.ts'),key=segment_order):
        try:duration=engine.check_media(p)
        except Exception:continue
        if duration>=3 and math.isfinite(duration):
            records.append({'path':str(p),'dur':duration,'score':0,'connection':p.parent.name,'received_at':p.stat().st_mtime})
    missing=max(0.,float(job.get('seconds',0) or 0)-sum(x['dur'] for x in records))
    if missing>0.05:
        records.insert(0,{'path':str(folder/'.unavailable-history'),'dur':missing,
                          'score':0,'connection':'unavailable',
                          'count':max(0,int(job.get('segments',0) or 0)-len(records))})
    return records


def save_timeline(folder,records):
    """Atomic metadata update before publishing the new capture counter."""
    target=folder/'capture-timeline.json'
    tmp=folder/'.capture-timeline.tmp'
    with tmp.open('w',encoding='utf-8') as out:
        json.dump(records,out,separators=(',',':'),allow_nan=False)
        out.flush()
        os.fsync(out.fileno())
    os.replace(tmp,target)


def segment_count(records):
    return sum(int(item.get('count',1)) for item in records)


def changed_files(paths,previous):
    """Partial TS growth counts as live progress, not just finalized segments."""
    items=[]
    for p in paths:
        try:items.append((str(p),p.stat().st_size))
        except FileNotFoundError:continue
    snapshot=tuple(items)
    old=dict(previous)
    return any(size>old.get(name,0) for name,size in snapshot),snapshot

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
    from .chat_signal import ScreenChat
    screen_chat=ScreenChat()
    history=[];completed=restore_timeline(folder,e,job,reconcile=True)
    centers=set(range(len(completed)))
    all_seconds=sum(float(x['dur']) for x in completed)
    from .live_blocks import LiveBlocks,TARGET_SECONDS
    blocks=LiveBlocks(folder,all_seconds)
    blocks.save()
    lastclip=all_seconds if completed else -999
    failures=0;attempt=0;stopped=False;paused=False;ended=False;storage_limited=False
    from .disk_guard import minimum_free_space_available
    try:min_free_gb=float(os.environ.get("CORTALIVE_MIN_FREE_GB","0"))
    except ValueError:min_free_gb=0
    def storage_available():return minimum_free_space_available(e.DATA,min_free_gb)
    if completed:
        save_timeline(folder,completed)
        e.logjob(jid,'RECONNECTING','Recuperando captura anterior',segment_count(completed),round(all_seconds,1))
    end_check=EndConfirmation()
    previous_indices=[int(p.name[11:]) for p in folder.glob('connection_*')
                      if p.is_dir() and p.name[11:].isdigit()]
    part_index=max(previous_indices,default=0)
    def ingest(path,allow_auto=True):
        nonlocal all_seconds,lastclip
        if str(path) in {x['path'] for x in completed} or not path.exists():return False
        if path.stat().st_size<5000:return False
        reviewed=getattr(e,'checked_segment_score',None)
        before_identity=path.stat()
        if reviewed:
            score,dur,audio_ok=reviewed(path,history)
        else:
            score,dur=e.score_segment(path,history)
            audio_ok=False
        if dur<3:return False
        if not math.isfinite(dur):return False
        completed.append({'path':str(path),'score':score,'dur':dur,'connection':path.parent.name,'received_at':min(time.time(),path.stat().st_mtime)})
        if audio_ok:
            try:
                after_identity=path.stat()
                floor=e.job_min_score(jid)
                if type(floor) is int and 0<=floor<=100 and 0<score<=100 and (
                    before_identity.st_size,before_identity.st_mtime_ns
                )==(after_identity.st_size,after_identity.st_mtime_ns):
                    completed[-1]['score_review']={
                        'version':1,'minimum':floor,'audio_ok':True,
                        'size':after_identity.st_size,'mtime_ns':after_identity.st_mtime_ns,
                    }
            except (AttributeError, OSError, TypeError, ValueError, sqlite3.Error):
                pass
        screen_chat.collect(path.parent.name)
        try:save_timeline(folder,completed)
        except Exception:
            completed.pop()
            raise
        if allow_auto:screen_chat.submit(completed[-1])
        all_seconds+=dur
        e.logjob(jid,'CAPTURING',f'Gravando live • {int(all_seconds)}s recebidos',
                 segment_count(completed),round(all_seconds,1))
        before=len(e.qry('SELECT id FROM marks WHERE job_id=? AND status="done"',(jid,)))
        e.render_pending_marks(jid,completed)
        after=len(e.qry('SELECT id FROM marks WHERE job_id=? AND status="done"',(jid,)))
        if after>before:lastclip=all_seconds
        if allow_auto and len(completed)>=3:
            lastclip=e.render_automatic_candidates(jid,completed,centers,lastclip)
        # Advance only logical boundaries. Never restart or splice the recorder,
        # reset its absolute offsets or repeat automated/manual marks.
        floor=101.  # An unavailable setting is not permission to extend.
        if all_seconds >= blocks.start + TARGET_SECONDS:
            try:floor=e.job_min_score(jid)
            except (AttributeError, ValueError, TypeError, OSError, sqlite3.Error):pass
        blocks.advance(completed,all_seconds,centers,floor=floor)
        blocks.save()
        # Safe retention uses closed blocks AND source references, independent
        # of capture/render progress. It fails closed on unknown manifests.
        from .block_retention import prune_closed_blocks
        prune_closed_blocks(e,jid,folder,completed,blocks.snapshot())
        return True

    while True:
        if not storage_available():
            storage_limited=True;break
        control=e.qry('SELECT stop,state,pause_requested FROM jobs WHERE id=?',(jid,),True)
        if control['stop']:
            stopped=True;break
        if control['state']=='PAUSED' or control['pause_requested']:
            e.logjob(jid,'PAUSED','Monitoramento pausado; segmentos e ID preservados',segment_count(completed),round(all_seconds,1))
            return
        attempt+=1
        # Before reopening media, honor a confirmed end or a different broadcast.
        # A positive first observation must be confirmed before recording more.
        evidence=probe_broadcast(job,e,jid)
        control=e.qry('SELECT stop,state,pause_requested FROM jobs WHERE id=?',(jid,),True)
        if control['stop']:
            stopped=True;break
        if control['state']=='PAUSED' or control['pause_requested']:
            e.logjob(jid,'PAUSED','Monitoramento pausado; segmentos e ID preservados',segment_count(completed),round(all_seconds,1))
            return
        if end_check.observe(evidence,time.monotonic()):
            ended=True;break
        if evidence is not None:
            e.logjob(jid,'RECONNECTING','Confirmando estado da transmissão',
                     segment_count(completed),round(all_seconds,1))
            deadline=time.monotonic()+6
            while time.monotonic()<deadline:
                control=e.qry('SELECT stop,state,pause_requested FROM jobs WHERE id=?',(jid,),True)
                if control['stop']:
                    stopped=True;break
                if control['state']=='PAUSED' or control['pause_requested']:
                    paused=True;break
                time.sleep(1)
            if stopped:break
            continue
        part_index+=1
        part=folder/f'connection_{part_index:02d}'
        e.logjob(jid,'CONNECTING' if attempt==1 else 'RECONNECTING',
                 'Conectando à live' if attempt==1 else f'Reconectando à transmissão • tentativa {attempt}')
        src=encoder=None
        created_part=False
        ingested=0;why='sem dados';log=None
        try:
            ref,piped=e.find_source(job['url'])
            if e.qry('SELECT stop FROM jobs WHERE id=?',(jid,),True)['stop']:
                stopped=True;break
            part.mkdir(exist_ok=False)
            created_part=True
            log=(part/'capture.log').open('ab')
            if piped:
                src=subprocess.Popen(ref,stdout=subprocess.PIPE,stderr=log)
                inp=['-i','pipe:0']
                stdin=src.stdout
            else:
                # Refresh source URL at *every* attempt, important for expiring Kick HLS URLs.
                network_opts=(['-rw_timeout','20000000','-reconnect','1',
                               '-reconnect_streamed','1','-reconnect_at_eof','1',
                               '-reconnect_delay_max','3'] if ref.startswith(('http://','https://')) else [])
                inp=network_opts+['-i',ref]
                stdin=None
            command=['ffmpeg','-hide_banner','-loglevel','error','-nostdin','-y']+inp+[
                     '-map','0:v:0','-map','0:a:0?','-c','copy',
                     '-f','segment','-segment_time','20','-segment_list',
                     str(part/'segments.csv'),'-segment_list_type','csv',
                     '-reset_timestamps','1',str(part/'seg_%06d.ts')]
            encoder=subprocess.Popen(command,stdin=stdin,stdout=subprocess.DEVNULL,stderr=log)
            if src and src.stdout:src.stdout.close()
            last_bytes=time.monotonic();snapshot=();stale=False
            while True:
                control=e.qry('SELECT stop,state,pause_requested FROM jobs WHERE id=?',(jid,),True)
                if control['stop']:
                    stopped=True;why='parado pelo usuário';break
                if control['state']=='PAUSED' or control['pause_requested']:
                    paused=True;why='pausado pelo usuário';break
                segments=sorted(part.glob('seg_*.ts'))
                updated,snapshot=changed_files(segments,snapshot)
                if updated:
                    last_bytes=time.monotonic()
                    if stale:
                        stale=False
                        e.logjob(jid,'CAPTURING','Recebendo vídeo novamente',segment_count(completed),round(all_seconds,1))
                elif not stale and time.monotonic()-last_bytes>PROGRESS_STALE_SECONDS:
                    stale=True
                    e.logjob(jid,'RECONNECTING','Aguardando novos dados da transmissão',segment_count(completed),round(all_seconds,1))
                before_ingest=ingested
                for seg in segments[:-1]:
                    if ingest(seg):ingested+=1
                if stale and ingested!=before_ingest and not updated:
                    e.logjob(jid,'RECONNECTING','Aguardando novos dados da transmissão',segment_count(completed),round(all_seconds,1))
                if encoder.poll() is not None:
                    why=f'captura interrompida (FFmpeg retornou {encoder.returncode})'
                    break
                if src and src.poll() is not None and encoder.poll() is None:
                    # FFmpeg may need a few seconds to flush and close the last segment.
                    why='fonte de vídeo desconectada'
                    if time.monotonic()-last_bytes>5:break
                if not storage_available():
                    storage_limited=True;why='reserva mínima de espaço em disco atingida';break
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
            for segment in sorted(part.glob('seg_*.ts'),key=segment_order) if created_part else ():
                try:
                    if ingest(segment,allow_auto=False):ingested+=1
                except Exception as exc:
                    with (part/'read_errors.log').open('a',encoding='utf-8') as out:
                        out.write(type(exc).__name__+'\n')
            if created_part and part.is_dir() and not any(part.glob('seg_*.ts')):
                # Failed attempts must not fill the disk with empty folders/logs.
                try:shutil.rmtree(part)
                except OSError:pass
        if paused:
            current=e.qry('SELECT state,pause_requested FROM jobs WHERE id=?',(jid,),True)
            if current and (current['state']=='PAUSED' or current['pause_requested']):
                e.logjob(jid,'PAUSED','Monitoramento pausado; segmentos e ID preservados',segment_count(completed),round(all_seconds,1))
                return
            paused=False
        if stopped or storage_limited:break
        try:
            (folder/'last-reconnect.log').write_text('Interrupção de captura; nova tentativa automática\n',encoding='utf-8')
        except OSError:pass
        if ingested:
            failures=0
        else:
            failures+=1
        if ingested:end_check.observe(None,time.monotonic())
        e.logjob(jid,'RECONNECTING',
                 'Conexão interrompida. Aguardando e tentando novamente automaticamente',
                 segment_count(completed),round(all_seconds,1))
        control=e.qry('SELECT stop,state,pause_requested FROM jobs WHERE id=?',(jid,),True)
        if control['stop']:
            stopped=True;break
        if control['state']=='PAUSED' or control['pause_requested']:
            e.logjob(jid,'PAUSED','Monitoramento pausado; segmentos e ID preservados',segment_count(completed),round(all_seconds,1))
            return
        delay=min(25,retry_delay(failures if failures else 1)*random.uniform(0.85,1.15))
        end=time.monotonic()+delay
        while time.monotonic()<end:
            control=e.qry('SELECT stop,state,pause_requested FROM jobs WHERE id=?',(jid,),True)
            if control['stop']:
                stopped=True;break
            if control['state']=='PAUSED' or control['pause_requested']:
                paused=True;break
            time.sleep(1)
        if stopped:break

    # Finalize pending marks and high-confidence candidates from any recovered segment.
    if completed and not storage_limited:
        try:e.render_pending_marks(jid,completed,final=True)
        except Exception as exc:(folder/'render.log').open('a').write(str(exc)+'\n')
        if ended and all_seconds>=45:
            # Only an already reserved story can finish after confirmed end.
            lastclip=e.render_automatic_candidates(jid,completed,centers,lastclip,final=True)
    count=len(e.qry('SELECT id FROM clips WHERE job_id=?',(jid,)))
    if storage_limited:
        state='FAILED';message=f'Captura pausada: reserva de espaço em disco atingida • {count} cortes salvos'
        e.exe('UPDATE channel_streams SET state="ERROR",updated=? WHERE job_id=?',(time.time(),jid))
    elif stopped:
        state='STOPPED';message=f'Parado por você • {count} cortes salvos'
    elif ended:
        state='DONE';message=f'Transmissão encerrada • {count} cortes salvos'
    else:
        raise RuntimeError('Captura saiu sem confirmação de término ou parada')
    blocks.finish(all_seconds,'storage' if storage_limited else 'stopped' if stopped else 'done')
    blocks.save()
    e.logjob(jid,state,message,segment_count(completed),round(all_seconds,1))
    if ended:
        e.exe('UPDATE channel_streams SET state="DONE",updated=? WHERE job_id=? AND manual_stop=0',(time.time(),jid))
