"""CortaLive Next: local-first live monitor, automatic contextual cuts, authenticated API.
Requires Python 3.10+, ffmpeg, ffprobe, yt-dlp; streamlink is recommended.
Only capture streams you have authorization to record/reuse.
"""
from __future__ import annotations
import argparse, hashlib, hmac, http.cookies, http.server, json, math, os, re, secrets, shutil, sqlite3, statistics, subprocess, sys, tempfile, threading, time, uuid
from pathlib import Path
from urllib.parse import urlsplit

ROOT=Path(__file__).resolve().parent.parent
DATA=Path(os.environ.get('CORTALIVE_DATA',str(ROOT/'data')))
DATA.mkdir(parents=True, exist_ok=True)
DB=DATA/'next.sqlite3'
KEYFILE=DATA/'token.txt'
if not KEYFILE.exists():
    KEYFILE.write_text(secrets.token_urlsafe(32),encoding='utf-8')
    try: os.chmod(KEYFILE,0o600)
    except OSError: pass
KEY=KEYFILE.read_text(encoding='utf-8').strip()
HOSTS={'youtube.com':'youtube','youtu.be':'youtube','twitch.tv':'twitch','kick.com':'kick','tiktok.com':'tiktok'}
STATE_ACTIVE=('QUEUED','CONNECTING','CAPTURING','ANALYZING','RENDERING')
STATES=STATE_ACTIVE+('STOPPED','FAILED','DONE')
LOCK=threading.RLock()


def db():
    conn=sqlite3.connect(DB,timeout=20)
    conn.row_factory=sqlite3.Row
    conn.execute('PRAGMA journal_mode=WAL')
    conn.executescript('''CREATE TABLE IF NOT EXISTS jobs (
     id TEXT PRIMARY KEY,url TEXT NOT NULL,platform TEXT NOT NULL,state TEXT NOT NULL,
     message TEXT NOT NULL,created REAL NOT NULL,updated REAL NOT NULL,
     segments INTEGER NOT NULL DEFAULT 0, seconds REAL NOT NULL DEFAULT 0,
     stop INTEGER NOT NULL DEFAULT 0);
     CREATE TABLE IF NOT EXISTS clips (
     id TEXT PRIMARY KEY,job_id TEXT NOT NULL,filename TEXT NOT NULL,
     title TEXT NOT NULL,score REAL NOT NULL,duration REAL NOT NULL,
     created REAL NOT NULL, transcript TEXT NOT NULL DEFAULT '',
     FOREIGN KEY(job_id) REFERENCES jobs(id));''')
    return conn


def qry(sql,params=(),one=False):
    with LOCK:
        c=db()
        try:
            rows=c.execute(sql,params).fetchone() if one else c.execute(sql,params).fetchall()
            return dict(rows) if one and rows is not None else ([dict(x) for x in rows] if not one else None)
        finally: c.close()


def exe(sql,params=()):
    with LOCK:
        c=db()
        try: c.execute(sql,params);c.commit()
        finally: c.close()


def logjob(jid,state=None,message=None,segments=None,seconds=None):
    vals=[];par=[]
    for k,v in [('state',state),('message',message),('segments',segments),('seconds',seconds)]:
        if v is not None: vals.append(k+'=?');par.append(v)
    vals.append('updated=?');par.append(time.time());par.append(jid)
    exe('UPDATE jobs SET '+','.join(vals)+' WHERE id=?',par)


def normalize_url(url):
    if not isinstance(url,str) or len(url)>2000: raise ValueError('Endereço inválido')
    try:
        u=urlsplit(url.strip())
        if u.scheme!='https' or u.username or u.password or u.port not in (None,443): raise ValueError()
        host=(u.hostname or '').lower()
        p=next((v for h,v in HOSTS.items() if host==h or host.endswith('.'+h)),None)
        if not p or not (u.path.strip('/') or u.query): raise ValueError()
        return p
    except ValueError: raise ValueError('Cole um link HTTPS válido do YouTube, Twitch, Kick ou TikTok')


def create(url):
    platform=normalize_url(url);j=uuid.uuid4().hex;now=time.time()
    exe('INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?,?,?)',(j,url.strip(),platform,'QUEUED','Aguardando computador',now,now,0,0,0))
    return qry('SELECT * FROM jobs WHERE id=?',(j,),True)


def check_media(path):
    r=subprocess.run(['ffprobe','-v','error','-show_entries','format=duration','-of','default=noprint_wrappers=1:nokey=1',str(path)],capture_output=True,text=True,timeout=18)
    if r.returncode: return 0
    try: return max(0.,float(r.stdout.strip()))
    except ValueError: return 0


def score_audio(path):
    """Extract objective sound activity, loudness and pauses. No fake 'AI certainty'."""
    try:
        proc=subprocess.run(['ffmpeg','-hide_banner','-nostdin','-i',str(path),'-vn',
                             '-af','volumedetect,silencedetect=noise=-38dB:d=0.3',
                             '-f','null','-'],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,text=True,timeout=40)
        s=proc.stderr
        mean=re.search(r'mean_volume:\s*(-?[\d.]+) dB',s)
        peak=re.search(r'max_volume:\s*(-?[\d.]+) dB',s)
        silence=sum(float(x) for x in re.findall(r'silence_duration:\s*([\d.]+)',s))
        return (float(mean.group(1)) if mean else -45.,float(peak.group(1)) if peak else -30.,silence)
    except (OSError,subprocess.TimeoutExpired): return (-45.,-30.,0.)


def score_segment(path,history):
    dur=check_media(path)
    if dur<2: return (0,dur)
    mean,peak,silence=score_audio(path)
    baseline=statistics.median([a[0] for a in history[-12:]]) if history else -29.
    surprise=max(0,min(25,(mean-baseline)*3.5))
    # Level, novelty, continuous action: higher score is a candidate, not proof of humor.
    intensity=max(0,min(25,(mean+45)*1.4))
    transient=max(0,min(20,(peak-mean-4)*1.2))
    speech=max(0,min(20,20*(1-min(1,silence/max(dur,1)))))
    value=max(0,min(100,10+intensity+transient+surprise+speech))
    history.append((mean,peak,silence,dur))
    return value,dur


def face_box(src):
    """Optional OpenCV Haar detector; never claim a webcam when none is detected."""
    try:
        import cv2
        cap=cv2.VideoCapture(str(src)); ok,img=cap.read();cap.release()
        if not ok: return None
        h,w=img.shape[:2]
        if w/h<1.25: return None
        cascade=cv2.CascadeClassifier(cv2.data.haarcascades+'haarcascade_frontalface_default.xml')
        gray=cv2.cvtColor(img,cv2.COLOR_BGR2GRAY)
        faces=cascade.detectMultiScale(gray,1.12,4,minSize=(max(28,w//50),max(28,h//50)))
        corners=[]
        for x,y,fw,fh in faces:
            if y<h*.54 and (x<w*.45 or x>w*.55) and fw<w*.27:
                corners.append((fw*fh,(x+fw/2)/w,(y+fh/2)/h))
        if not corners:return None
        _,x,y=max(corners)
        return ('left' if x<.5 else 'right',round(x,3),round(y,3))
    except Exception:return None


def ffmpeg_filter(src,box=None):
    # Vertical top shows detected streamer; bottom shows reacted content. No black gap.
    if box:
        side,fx,fy=box
        # Webcam overlay usually occupies a corner; crop around the detected face.
        x='0' if side=='left' else 'iw*0.66'
        top=f'[0:v]crop=iw*0.34:ih*0.53:{x}:0,scale=540:420:force_original_aspect_ratio=increase,crop=540:420,setsar=1[top]'
        bottom='[0:v]crop=iw*0.75:ih*0.82:iw*0.125:ih*0.18,scale=540:540:force_original_aspect_ratio=increase,crop=540:540,setsar=1[bottom]'
        return top+';'+bottom+';[top][bottom]vstack=inputs=2,format=yuv420p[out]'
    return '[0:v]scale=540:960:force_original_aspect_ratio=increase,crop=540:960,setsar=1,format=yuv420p[out]'


def transcribe(src):
    if os.environ.get('CORTALIVE_TRANSCRIBE','0')!='1': return []
    try:
        from faster_whisper import WhisperModel
        model=WhisperModel(os.environ.get('CORTALIVE_WHISPER_MODEL','tiny'),device='cpu',compute_type='int8',cpu_threads=2)
        segs,info=model.transcribe(str(src),language='pt',vad_filter=True,beam_size=1)
        return [(round(x.start,2),round(x.end,2),x.text.strip()) for x in segs if x.text.strip()]
    except Exception: return []


def make_ass(lines,path):
    def esc(s):return s.replace('\\','').replace('{','(').replace('}',')').replace('\n',' ')
    s='''[Script Info]\nScriptType: v4.00+\nPlayResX: 540\nPlayResY: 960\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\nStyle: Words,Arial,38,&H00FFFFFF,&H0000FFFF,&H00101010,&H00000000,-1,0,0,0,100,100,0,0,1,3,1,2,35,35,85,1\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n'''
    def t(v):
        h=int(v//3600);m=int((v%3600)//60);sec=v%60
        return f'{h}:{m:02d}:{sec:05.2f}'
    for a,b,txt in lines:
        # Short sentence chunks yield dynamic captions, not a static black bar.
        words=txt.split(); n=max(1,math.ceil(len(words)/6))
        for i in range(n):
            x=a+(b-a)*i/n;y=a+(b-a)*(i+1)/n
            caption=' '.join(words[i*6:(i+1)*6]);
            s+=f'Dialogue: 0,{t(x)},{t(y)},Words,,0,0,0,,{esc(caption)}\n'
    path.write_text(s,encoding='utf-8-sig')


def render_clip(jid,files,score,offset=0,seconds=50):
    if not files:return None
    cid=uuid.uuid4().hex;dest=DATA/'clips';dest.mkdir(exist_ok=True)
    scratch=DATA/'temp'/cid;scratch.mkdir(parents=True,exist_ok=True)
    listfile=scratch/'concat.txt'
    def escfile(x):return str(x.resolve()).replace('\\','/').replace("'","'\\''")
    listfile.write_text(''.join("file '"+escfile(p)+"'\n" for p in files),encoding='utf-8')
    output=dest/(cid+'.mp4')
    intermediate=scratch/'joined.mkv'
    try:
        r=subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-nostdin','-y','-f','concat','-safe','0','-i',str(listfile),'-c','copy',str(intermediate)],capture_output=True,text=True,timeout=120)
        if r.returncode: raise RuntimeError('Não foi possível unir os blocos: '+r.stderr[-260:])
        available=check_media(intermediate)
        if available<5:raise RuntimeError('Material insuficiente para corte')
        start=min(max(0,offset),max(0,available-5));duration=min(seconds,available-start)
        box=face_box(intermediate)
        cut=scratch/'cut.mp4'
        r=subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-nostdin','-y','-ss',str(start),'-i',str(intermediate),'-t',str(duration),
                          '-filter_complex',ffmpeg_filter(intermediate,box),'-map','[out]','-map','0:a:0?',
                          '-r','25','-c:v','libx264','-preset','ultrafast','-crf','28','-c:a','aac','-b:a','96k','-movflags','+faststart',str(cut)],capture_output=True,text=True,timeout=240)
        if r.returncode:raise RuntimeError('Falha ao editar vídeo: '+r.stderr[-280:])
        lines=transcribe(cut)
        if lines:
            ass=scratch/'subtitle.ass';make_ass(lines,ass)
            # ASS path is simple and has no spaces on the worker by default.
            r=subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-nostdin','-y','-i',str(cut),'-vf','ass='+str(ass).replace('\\','/').replace(':','\\:'),'-c:v','libx264','-preset','ultrafast','-crf','28','-c:a','copy',str(output)],capture_output=True,text=True,timeout=240)
            if r.returncode:shutil.copy2(cut,output)
        else:shutil.copy2(cut,output)
        text=' '.join(x[2] for x in lines).strip()
        title=(text[:70].rsplit(' ',1)[0].strip() if text else f'Melhor momento da live • {time.strftime("%H:%M")}')
        if not title:title='Destaque da transmissão'
        true_duration=check_media(output)
        if true_duration<2:raise RuntimeError('Arquivo de clipe inválido')
        exe('INSERT INTO clips VALUES (?,?,?,?,?,?,?,?)',(cid,jid,output.name,title,round(score,1),round(true_duration,1),time.time(),text[:10000]))
        return cid
    finally:shutil.rmtree(scratch,ignore_errors=True)


def find_source(url):
    """Prefer streamlink for live continuity, fall back to yt-dlp for platform changes."""
    if __import__('importlib.util',fromlist=['find_spec']).find_spec('streamlink'):
        return [sys.executable,'-m','streamlink','--stdout','--retry-open','2',url,'720p,480p,best'], True
    if __import__('importlib.util',fromlist=['find_spec']).find_spec('yt_dlp') or shutil.which('yt-dlp'):
        runner=[sys.executable,'-m','yt_dlp'] if __import__('importlib.util',fromlist=['find_spec']).find_spec('yt_dlp') else ['yt-dlp']
        r=subprocess.run(runner+['--no-playlist','-g','-f','b',url],capture_output=True,text=True,timeout=55)
        if r.returncode:raise RuntimeError('Fonte indisponível: '+r.stderr.strip()[-250:])
        stream=next((x.strip() for x in r.stdout.splitlines() if x.startswith('https://')),None)
        if not stream:raise RuntimeError('Nenhuma mídia acessível nesta transmissão')
        return stream,False
    raise RuntimeError('Instale streamlink ou yt-dlp para capturar lives')


def work(jid):
    job=qry('SELECT * FROM jobs WHERE id=?',(jid,),True)
    folder=DATA/'sessions'/jid;folder.mkdir(parents=True,exist_ok=True)
    logjob(jid,'CONNECTING','Verificando transmissão')
    source=encoder=None;history=[];completed=[];cutcenters=set();lastclipat=-999
    try:
        ref,piped=find_source(job['url'])
        streamlog=(folder/'capture.log').open('ab')
        if piped:
            source=subprocess.Popen(ref,stdout=subprocess.PIPE,stderr=streamlog)
            inp=['-i','pipe:0'];stdin=source.stdout
        else:
            inp=['-i',ref];stdin=None
        cmd=['ffmpeg','-hide_banner','-loglevel','error','-nostdin','-y']+inp+[
              '-map','0:v:0','-map','0:a:0?','-c','copy','-f','segment','-segment_time','20',
              '-segment_list',str(folder/'segments.csv'),'-segment_list_type','csv','-reset_timestamps','1',str(folder/'seg_%06d.ts')]
        encoder=subprocess.Popen(cmd,stdin=stdin,stdout=subprocess.DEVNULL,stderr=streamlog)
        if source and source.stdout:source.stdout.close()
        last_progress=time.monotonic();begin=last_progress
        while True:
            job=qry('SELECT * FROM jobs WHERE id=?',(jid,),True)
            if job['stop']:break
            # All but the latest file are closed; ingest with real media checks.
            segments=sorted(folder.glob('seg_*.ts'))
            for path in segments[:-1]:
                if str(path) in {x['path'] for x in completed}:continue
                if path.stat().st_size<5000:continue
                score,dur=score_segment(path,history)
                if dur<3:continue
                completed.append({'path':str(path),'score':score,'dur':dur})
                last_progress=time.monotonic()
                secs=sum(x['dur'] for x in completed)
                logjob(jid,'CAPTURING',f'Vídeo recebido • {int(secs)}s gravados',len(completed),round(secs,1))
                # Center candidate on completed[-2], leave following segment for context.
                if len(completed)>=3:
                    center=len(completed)-2
                    central=completed[center]
                    if center not in cutcenters and secs-lastclipat>=95 and (central['score']>=43 or (lastclipat<0 and secs>=65)):
                        cutcenters.add(center)
                        try:
                            logjob(jid,'ANALYZING','Selecionando contexto e editando corte')
                            selection=completed[center-1:center+2]
                            outfile=render_clip(jid,[Path(x['path']) for x in selection],central['score'],offset=5,seconds=48)
                            if outfile: lastclipat=secs
                        except Exception as ex:
                            (folder/'render.log').open('a',encoding='utf-8').write(str(ex)+'\n')
                        finally:
                            logjob(jid,'CAPTURING',f'Monitoramento ativo • {len(completed)} blocos',len(completed),round(secs,1))
            # Keep last 10 min + grace; clip processing finishes before buffer eviction.
            for x in completed[:-34]:
                p=Path(x['path']);
                if p.exists():p.unlink(missing_ok=True)
            if encoder.poll() is not None:
                break  # Final segment is still valid even for a short live.
            if time.monotonic()-last_progress>95 and time.monotonic()-begin>95:
                raise RuntimeError('Transmissão parada ou inacessível (sem novos blocos por 95s)')
            time.sleep(2)
        # On stop, close ffmpeg and ingest last finalized .ts if valid.
        if encoder and encoder.poll() is None:encoder.terminate();encoder.wait(timeout=8)
        if source and source.poll() is None:source.terminate();source.wait(timeout=5)
        final=sorted(folder.glob('seg_*.ts'))
        for p in final:
            if str(p) in {x['path'] for x in completed}:continue
            if p.stat().st_size<5000:continue
            sc,dur=score_segment(p,history)
            if dur>3:completed.append({'path':str(p),'score':sc,'dur':dur})
        secs=sum(x['dur'] for x in completed)
        # Even a short stream should yield one real clip when at least 12s were captured.
        if secs>=12 and not qry('SELECT * FROM clips WHERE job_id=?',(jid,)):
            try:
                logjob(jid,'ANALYZING','Editando último momento com contexto')
                chosen=completed[-3:]
                render_clip(jid,[Path(x['path']) for x in chosen],max(x['score'] for x in chosen),offset=0,seconds=min(48,secs))
            except Exception as ex:
                (folder/'render.log').open('a',encoding='utf-8').write(str(ex)+'\n')
        logjob(jid,'DONE' if completed else 'STOPPED','Monitoramento finalizado',len(completed),round(secs,1))
    except Exception as e:
        logjob(jid,'FAILED',str(e)[:280]);(folder/'error.txt').write_text(str(e),encoding='utf-8')
    finally:
        for p in (encoder,source):
            if p and p.poll() is None:
                try:p.terminate();p.wait(timeout=4)
                except Exception:p.kill()


def worker_loop():
    # Resume only queued jobs. Interrupted jobs are marked FAILED rather than falsely CAPTURING.
    while True:
        try:
            jobs=qry('SELECT * FROM jobs WHERE state="QUEUED" ORDER BY created LIMIT 1')
            if jobs:work(jobs[0]['id'])
            else:time.sleep(2)
        except Exception as e:print('Worker:',e,file=sys.stderr);time.sleep(4)


class Handler(http.server.BaseHTTPRequestHandler):
    server_version='CortaLiveNext/1.0'
    def auth(self):
        bearer=self.headers.get('Authorization','')
        cookie=http.cookies.SimpleCookie()
        try:cookie.load(self.headers.get('Cookie',''))
        except Exception:pass
        val=cookie.get('cortalive_session')
        return hmac.compare_digest(bearer,'Bearer '+KEY) or (val is not None and hmac.compare_digest(val.value,KEY))
    def out(self,status,payload):
        b=json.dumps(payload,ensure_ascii=False).encode()
        self.send_response(status);self.send_header('Content-Type','application/json; charset=utf-8')
        self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
    def body(self):
        n=int(self.headers.get('Content-Length','0'))
        if n<1 or n>8192:raise ValueError('Tamanho inválido')
        obj=json.loads(self.rfile.read(n))
        if not isinstance(obj,dict):raise ValueError('JSON inválido')
        return obj
    def servefile(self,path,mime='text/html; charset=utf-8'):
        if not path.is_file():return self.send_error(404)
        sz=path.stat().st_size
        self.send_response(200);self.send_header('Content-Type',mime);self.send_header('Cache-Control','no-store')
        self.send_header('Content-Length',str(sz));self.send_header('Content-Disposition','inline; filename="'+path.name+'"');self.end_headers()
        with path.open('rb') as f:shutil.copyfileobj(f,self.wfile)
    def do_GET(self):
        path=urlsplit(self.path).path
        if path in ('/','/app.js','/style.css'):
            p=ROOT/'web'/('index.html' if path=='/' else path[1:]);return self.servefile(p,{'/':'text/html; charset=utf-8','/app.js':'text/javascript; charset=utf-8','/style.css':'text/css; charset=utf-8'}[path])
        if path=='/health':return self.out(200,{'ok':True,'name':'CortaLive Next','version':'1.0'})
        if not self.auth():return self.out(401,{'error':'Faça login com a chave do computador'})
        if path=='/api/status':
            jobs=qry('SELECT * FROM jobs ORDER BY created DESC LIMIT 20');clips=qry('SELECT * FROM clips ORDER BY created DESC LIMIT 50')
            return self.out(200,{'jobs':jobs,'clips':clips,'total_clips':len(clips)})
        if re.fullmatch(r'/api/clips/[a-f0-9]{32}/video',path):
            cid=path.split('/')[3];c=qry('SELECT * FROM clips WHERE id=?',(cid,),True)
            if not c:return self.out(404,{'error':'Clipe não encontrado'})
            return self.servefile(DATA/'clips'/c['filename'],'video/mp4')
        return self.out(404,{'error':'Rota não encontrada'})
    def do_POST(self):
        path=urlsplit(self.path).path
        try:b=self.body()
        except Exception:return self.out(400,{'error':'JSON inválido'})
        if path=='/api/login':
            if not hmac.compare_digest(str(b.get('key','')),KEY):return self.out(401,{'error':'Chave incorreta'})
            payload=b'{"ok":true}'
            self.send_response(200);self.send_header('Content-Type','application/json')
            self.send_header('Set-Cookie','cortalive_session='+KEY+'; HttpOnly; SameSite=Strict; Path=/')
            self.send_header('Content-Length',str(len(payload)));self.end_headers();return self.wfile.write(payload)
        if not self.auth():return self.out(401,{'error':'Não autenticado'})
        if path=='/api/jobs':
            try:return self.out(201,create(b.get('url')))
            except ValueError as e:return self.out(400,{'error':str(e)})
        if re.fullmatch(r'/api/jobs/[a-f0-9]{32}/stop',path):
            jid=path.split('/')[3];exe('UPDATE jobs SET stop=1 WHERE id=?',(jid,));return self.out(200,{'ok':True})
        if re.fullmatch(r'/api/clips/[a-f0-9]{32}/delete',path):
            cid=path.split('/')[3];c=qry('SELECT * FROM clips WHERE id=?',(cid,),True)
            if c:
                (DATA/'clips'/c['filename']).unlink(missing_ok=True)
                exe('DELETE FROM clips WHERE id=?',(cid,))
            return self.out(200,{'ok':True})
        return self.out(404,{'error':'Rota não encontrada'})
    def log_message(self,fmt,*args):print('HTTP',self.address_string(),fmt%args)


def main():
    a=argparse.ArgumentParser();a.add_argument('--host',default='0.0.0.0');a.add_argument('--port',type=int,default=8766);a.add_argument('--self-test',action='store_true');a.add_argument('--sample',help='Render a local authorized file for end-to-end test');o=a.parse_args()
    if o.sample:
        p=Path(o.sample)
        if not p.is_file():raise SystemExit('Arquivo não encontrado')
        j=uuid.uuid4().hex
        now=time.time()
        exe('INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?,?)',(j,p.as_uri(),'local','ANALYZING','Teste com vídeo local',now,now,1,check_media(p),0))
        c=render_clip(j,[p],65,offset=0,seconds=min(50,check_media(p)));logjob(j,'DONE','Teste concluído')
        print(json.dumps({'job':j,'clip':c,'path':str(DATA/'clips'/(c+'.mp4'))},ensure_ascii=False));return
    # A restart must not display stale 'capturing' statuses.
    exe('UPDATE jobs SET state="FAILED",message="Processo interrompido; inicie outra captura" WHERE state IN ("CONNECTING","CAPTURING","ANALYZING","RENDERING")')
    threading.Thread(target=worker_loop,daemon=True,name='cortalive-monitor').start()
    print('CORTALIVE-READY',o.host,o.port,flush=True)
    print('CHAVE_DE_PAREAMENTO:',KEY,flush=True)
    server=http.server.ThreadingHTTPServer((o.host,o.port),Handler)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()
if __name__=='__main__':main()
