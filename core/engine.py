"""CortaLive Next: local-first live monitor, automatic contextual cuts, authenticated API.
Requires Python 3.10+, ffmpeg, ffprobe, yt-dlp; streamlink is recommended.
Only capture streams you have authorization to record/reuse.
"""
from __future__ import annotations
import argparse, hashlib, hmac, http.cookies, http.server, importlib.util, json, math, os, re, secrets, shutil, sqlite3, statistics, subprocess, sys, tempfile, threading, time, uuid
from pathlib import Path
from urllib.parse import urlsplit

ROOT=Path(__file__).resolve().parent.parent
ASSETS=ROOT/'assets' # v221-upper-logo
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
RENDER_LOCK=threading.Lock()  # low-memory PC: one video render at a time
TRANSCRIBE_LOCK=threading.Lock()
MODEL_CACHE={}
MAX_STREAMS=3
MIN_AUTO_SCORE=86 # User requested strictly above 85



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
     FOREIGN KEY(job_id) REFERENCES jobs(id));
     CREATE TABLE IF NOT EXISTS marks (
     id TEXT PRIMARY KEY, job_id TEXT NOT NULL, offset REAL NOT NULL,
     created REAL NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
     clip_id TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '');
     CREATE INDEX IF NOT EXISTS marks_job_idx ON marks(job_id,created);
     CREATE TABLE IF NOT EXISTS layouts (job_id TEXT PRIMARY KEY,camera TEXT NOT NULL DEFAULT 'auto');''')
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
    with LOCK:
        if len(qry('SELECT id FROM jobs WHERE state IN ("QUEUED","CONNECTING","CAPTURING","ANALYZING","RENDERING")'))>=MAX_STREAMS:
            raise ValueError('Limite de 3 lives simultâneas. Pare uma transmissão para iniciar outra.')
        exe('INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?,?,?)',(j,url.strip(),platform,'QUEUED','Aguardando motor disponível',now,now,0,0,0))
        exe('INSERT INTO layouts (job_id,camera) VALUES (?,?)',(j,'auto'))
    return qry('SELECT * FROM jobs WHERE id=?',(j,),True)


def set_camera(jid,value):
    if value not in ('auto','left','right','full'):
        raise ValueError('Escolha câmera automática, esquerda, direita ou vídeo completo')
    if not qry('SELECT id FROM jobs WHERE id=?',(jid,),True):raise ValueError('Monitoramento não encontrado')
    exe('INSERT INTO layouts(job_id,camera) VALUES(?,?) ON CONFLICT(job_id) DO UPDATE SET camera=excluded.camera',(jid,value))
    return {'ok':True,'camera':value,'message':'Configuração aplicada aos próximos cortes'}


def mark_moment(jid,note=''):
    with LOCK:
        job=qry('SELECT * FROM jobs WHERE id=?',(jid,),True)
        if not job:raise ValueError('Monitoramento não encontrado')
        if job['state'] not in ('CAPTURING','ANALYZING','RENDERING') or job['seconds']<3:
            raise ValueError('Espere o primeiro bloco de vídeo antes de marcar')
        # mark a moment within the current not-yet-closed ~20s segment
        anchor=max(0,float(job['seconds'])+min(16,max(0,time.time()-job['updated'])))
        markid=uuid.uuid4().hex
        exe('INSERT INTO marks(id,job_id,offset,created,status,clip_id,note) VALUES (?,?,?,?,?,?,?)',
            (markid,jid,round(anchor,2),time.time(),'pending','',str(note or '')[:120]))
    return qry('SELECT * FROM marks WHERE id=?',(markid,),True)


def delete_job(jid):
    with LOCK:
        job=qry('SELECT * FROM jobs WHERE id=?',(jid,),True)
        if not job:raise ValueError('Monitoramento não encontrado')
        if job['state'] in STATE_ACTIVE:raise ValueError('Pare a live e aguarde finalizar antes de excluir')
        exe('DELETE FROM marks WHERE job_id=?',(jid,))
        exe('DELETE FROM layouts WHERE job_id=?',(jid,))
        exe('DELETE FROM jobs WHERE id=?',(jid,))
    # Preserve separately saved clips from this job; delete only capture history.
    shutil.rmtree(DATA/'sessions'/jid,ignore_errors=True)
    return {'ok':True,'clips_preserved':True}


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
    # FFmpeg-based overlay detector works without cv2 on Termux.
    # It has first priority to avoid mistaking in-game faces for the streamer.
    try:
        from .webcam_ffmpeg import detect as detect_with_ffmpeg
        found=detect_with_ffmpeg(src)
        if found:return found
    except Exception as exc:
        print('Aviso detector FFmpeg:',str(exc)[:120],file=sys.stderr)
    try:
        from .webcam import detect
        detected=detect(src)
        if detected and float(detected[2])<.29:return detected
        from .webcam import detect_overlay
        overlay=detect_overlay(src)
        if overlay:return overlay
    except Exception:pass
    """Require stable face in a likely *top webcam overlay* across time.

    A face inside the gameplay is not evidence of a webcam; if detection is
    ambiguous the player is shown intact, rather than showing the wrong person.
    """
    try:
        import cv2
        cap=cv2.VideoCapture(str(src))
        if not cap.isOpened():return None
        count=max(1,int(cap.get(cv2.CAP_PROP_FRAME_COUNT)))
        fps=max(1.,float(cap.get(cv2.CAP_PROP_FPS)) or 25.)
        samples=[0,4,10,18,26]
        cascade=cv2.CascadeClassifier(cv2.data.haarcascades+'haarcascade_frontalface_default.xml')
        hits=[]
        for sec in samples:
            cap.set(cv2.CAP_PROP_POS_FRAMES,min(count-1,int(sec*fps)))
            ok,im=cap.read()
            if not ok:continue
            h,w=im.shape[:2]
            if w/h<1.20:continue
            reduced=cv2.resize(im,(960,round(h*960/w))) if w>960 else im
            hh,ww=reduced.shape[:2]
            gray=cv2.cvtColor(reduced,cv2.COLOR_BGR2GRAY)
            faces=cascade.detectMultiScale(gray,scaleFactor=1.1,minNeighbors=5,
                minSize=(max(25,ww//36),max(25,hh//24)))
            for x,y,fw,fh in faces:
                cx=(x+fw/2)/ww;cy=(y+fh/2)/hh
                if cy>.29 or (.38<cx<.62) or fw/ww>.19:continue
                hits.append(('left' if cx<.5 else 'right',cx,cy,sec))
        cap.release()
        for side in ('left','right'):
            group=[h for h in hits if h[0]==side]
            for hit in group:
                peers=[x for x in group if abs(x[1]-hit[1])<.095 and abs(x[2]-hit[2])<.09]
                if len({x[3] for x in peers})>=2:
                    return (side,round(statistics.median(x[1] for x in peers),3),round(statistics.median(x[2] for x in peers),3))
        return None
    except Exception:return None


def ffmpeg_filter(src,box=None,with_subtitles=False,with_logo=False):
    """9:16 reaction edit: one tight webcam panel, one sharp gameplay panel.

    No blurred duplicate gameplay. The chosen camera corner never reappears
    inside the game panel. For sources without a webcam, show only gameplay.
    """
    width=int(os.environ.get('CORTALIVE_RENDER_WIDTH','720'))
    width=1080 if width>=1080 else 720
    height=width*16//9
    top_h=round(height*530/1280)
    bottom_h=height-top_h
    if box:
        side=box[0]
        webcam_w=.246; webcam_h=.260
        xpos='0' if side=='left' else f'iw*{1-webcam_w:.3f}'
        ypos='0' if side=='left' else 'ih*0.04'
        top=(f'[cam]crop=iw*{webcam_w:.3f}:ih*{webcam_h:.3f}:{xpos}:{ypos},'
             f'scale={width}:{top_h}:force_original_aspect_ratio=increase:flags=lanczos,'
             f'crop={width}:{top_h},setsar=1[top]')
        gameplay_ratio=width/bottom_h
        shift='.55' if side=='left' else '.45'
        bottom=(f'[game]crop=ih*{gameplay_ratio:.6f}:ih:'
                f'(iw-ih*{gameplay_ratio:.6f})*{shift}:0,'
                f'scale={width}:{bottom_h}:flags=lanczos,setsar=1[bottom]')
        graph=f'[0:v]split=2[cam][game];{top};{bottom};[top][bottom]vstack=inputs=2,format=yuv420p[pre]'
    else:
        # No webcam: never claim the gameplay is a facecam.
        ratio=width/height
        graph=(f'[0:v]crop=ih*{ratio:.6f}:ih:(iw-ih*{ratio:.6f})/2:0,'
               f'scale={width}:{height}:flags=lanczos,setsar=1,format=yuv420p[pre]')
    current='pre'
    if with_logo:
        logo_width=round(width*.205)
        margin=round(width*.02)
        graph+=(f';movie=logo.png,scale={logo_width}:-1,format=rgba,'
                f'colorkey=0x000000:0.18:0.08[logo];'
                f'[{current}][logo]overlay=W-w-{margin}:{margin}:format=auto[branded]')
        current='branded'
    return graph+(f';[{current}]ass=subtitles.ass[out]' if with_subtitles
                  else f';[{current}]null[out]')


def transcribe(src):
    if os.environ.get('CORTALIVE_TRANSCRIBE','1')!='1': return []
    try:
        from faster_whisper import WhisperModel
        with TRANSCRIBE_LOCK:
            name=os.environ.get('CORTALIVE_WHISPER_MODEL','base')
            if name not in MODEL_CACHE:
                MODEL_CACHE[name]=WhisperModel(name,device='cpu',compute_type='int8',cpu_threads=2)
            # Decode the PCM16 mono WAV directly to avoid PyAV 19 incompatibility.
            import wave,numpy as np
            with wave.open(str(src),'rb') as wav:
                if (wav.getnchannels(),wav.getsampwidth(),wav.getframerate())!=(1,2,16000):
                    raise ValueError('Áudio precisa ser WAV PCM16 mono 16 kHz')
                samples=np.frombuffer(wav.readframes(wav.getnframes()),dtype=np.int16).astype(np.float32)/32768.0
            segs,_=MODEL_CACHE[name].transcribe(samples,language='pt',vad_filter=True,beam_size=3,
                                                  condition_on_previous_text=False)
            clean=[]
            for x in segs:
                phrase=x.text.strip()
                tokens=re.findall(r'\w+',phrase.lower(),re.UNICODE)
                if len(tokens)<2 or len(phrase)>165:continue
                if len(tokens)>7 and len(set(tokens))/len(tokens)<0.42:continue
                if x.avg_logprob<-0.95 or x.no_speech_prob>0.72:continue
                clean.append((round(x.start,2),round(x.end,2),phrase))
            return clean
    except Exception as e:
        print('Transcrição indisponível:',str(e)[:140],file=sys.stderr)
        return []


def smart_title(lines,manual=False):
    sentences=[]
    original=[x for x in lines if len(x)>3 and x[3]=='streamer'] or lines
    for item in original:
        _,_,s=item[:3]
        for part in re.split(r'(?<=[!?.])\s+',s):
            part=re.sub(r'\s+',' ',part).strip(' -,.')
            if 14<=len(part)<=100:
                quality=(min(60,len(part))*.25)+(6 if '?' in part or '!' in part else 0)
                quality+=min(12,len(set(part.lower().split())))
                sentences.append((quality,part))
    if sentences:
        title=max(sentences,key=lambda x:x[0])[1][:84].strip()
        if len(title)>72:title=title[:72].rsplit(' ',1)[0]
        return title[0].upper()+title[1:]
    return 'Momento marcado por você' if manual else 'Destaque de áudio da transmissão'


def make_ass(lines,path):
    from .speaker import make_ass as render_speaker_captions
    return render_speaker_captions(lines,path)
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


def render_clip(jid,files,score,offset=0,seconds=50,manual=False):
    if not files:return None
    # Recording never waits for UI. Only one CPU-heavy render on a 3GB Windows PC.
    with RENDER_LOCK:
        cid=uuid.uuid4().hex;dest=DATA/'clips';dest.mkdir(exist_ok=True)
        scratch=DATA/'temp'/cid;scratch.mkdir(parents=True,exist_ok=True)
        listfile=scratch/'concat.txt'
        def escfile(x):return str(x.resolve()).replace('\\','/').replace("'","'\\''")
        listfile.write_text(''.join("file '"+escfile(p)+"'\n" for p in files),encoding='utf-8')
        output=dest/(cid+'.mp4'); intermediate=scratch/'joined.mkv'
        try:
            r=subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-nostdin','-y','-f','concat','-safe','0','-i',str(listfile),'-c','copy',str(intermediate)],capture_output=True,text=True,timeout=120)
            if r.returncode:raise RuntimeError('Não foi possível unir blocos: '+r.stderr[-220:])
            available=check_media(intermediate)
            if available<5:raise RuntimeError('Material insuficiente para corte')
            start=min(max(0,offset),max(0,available-5));duration=min(seconds,available-start)
            # Speech is transcribed from a temporary audio-only WAV, before encoding
            # so adding subtitles does not unnecessarily re-encode the MP4 twice.
            wav=scratch/'speech.wav'
            has_audio=subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-nostdin','-y','-ss',str(start),'-i',str(intermediate),'-t',str(duration),'-vn','-ac','1','-ar','16000',str(wav)],capture_output=True,timeout=55).returncode==0
            lines=transcribe(wav) if has_audio and wav.exists() else []
            layout=qry('SELECT camera FROM layouts WHERE job_id=?',(jid,),True)
            mode=(layout or {}).get('camera','auto')
            box= None if mode=='full' else (('left',.16,.16) if mode=='left' else ('right',.84,.16) if mode=='right' else face_box(intermediate))
            if lines:
                from .speaker import classify
                lines=classify(intermediate,lines,box,start=start)
                make_ass(lines,scratch/'subtitles.ass')
            logo=ASSETS/'clipesdss_logo.png'
            if logo.is_file():shutil.copy2(logo,scratch/'logo.png')
            filters=ffmpeg_filter(intermediate,box,with_subtitles=bool(lines),with_logo=(scratch/'logo.png').is_file())
            r=subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-nostdin','-y',
                   '-ss',str(start),'-i',str(intermediate),'-t',str(duration),'-filter_complex',filters,
                   '-map','[out]','-map','0:a:0?','-r','30','-c:v','libx264','-preset','veryfast',
                   '-crf','19','-pix_fmt','yuv420p','-c:a','aac','-b:a','160k',
                   '-movflags','+faststart',str(output)],cwd=scratch,capture_output=True,text=True,timeout=360)
            if r.returncode:raise RuntimeError('Falha ao editar vídeo: '+r.stderr[-350:])
            text=' '.join(x[2] for x in lines).strip()
            title=smart_title(lines,manual)
            true_duration=check_media(output)
            if true_duration<2:raise RuntimeError('Arquivo inválido')
            exe('INSERT INTO clips VALUES (?,?,?,?,?,?,?,?)',
                (cid,jid,output.name,title,round(score,1),round(true_duration,1),time.time(),text[:10000]))
            return cid
        finally:shutil.rmtree(scratch,ignore_errors=True)


def find_source(url):
    """Prefer streamlink for live continuity, fall back to yt-dlp for platform changes."""
    if importlib.util.find_spec('streamlink') is not None:
        return [sys.executable,'-m','streamlink','--stdout','--retry-open','2',url,'1080p,720p,best'], True
    if importlib.util.find_spec('yt_dlp') is not None or shutil.which('yt-dlp'):
        runner=[sys.executable,'-m','yt_dlp'] if importlib.util.find_spec('yt_dlp') is not None else ['yt-dlp']
        r=subprocess.run(runner+['--no-playlist','-g','-f','b',url],capture_output=True,text=True,timeout=55)
        if r.returncode:raise RuntimeError('Fonte indisponível: '+r.stderr.strip()[-250:])
        stream=next((x.strip() for x in r.stdout.splitlines() if x.startswith('https://')),None)
        if not stream:raise RuntimeError('Nenhuma mídia acessível nesta transmissão')
        return stream,False
    raise RuntimeError('Instale streamlink ou yt-dlp para capturar lives')


def render_pending_marks(jid,completed,final=False):
    """Manual marks are always preferred; preserve pre/post context where possible."""
    total=sum(x['dur'] for x in completed)
    for m in qry('SELECT * FROM marks WHERE job_id=? AND status="pending" ORDER BY created',(jid,)):
        if total<m['offset']+16 and not final:continue
        desired_a=max(0,m['offset']-25);desired_b=min(total,m['offset']+30)
        if desired_b-desired_a<5:continue
        current=0;chosen=[];first=0
        for x in completed:
            right=current+x['dur']
            if right>desired_a and current<desired_b:
                if not chosen:first=current
                chosen.append(Path(x['path']))
            current=right
        if not chosen:continue
        try:
            logjob(jid,'ANALYZING','Editando momento marcado com contexto')
            clipid=render_clip(jid,chosen,99,offset=max(0,desired_a-first),
                               seconds=min(60,desired_b-desired_a),manual=True)
            if clipid:exe('UPDATE marks SET status="done",clip_id=? WHERE id=?',(clipid,m['id']))
        except Exception as exc:
            exe('UPDATE marks SET status="error",note=? WHERE id=?',
                (str(exc)[:110],m['id']))
            print('Falha na marcação:',exc,file=sys.stderr)
    return total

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
                # Prioritize marks and avoid an automatic duplicate of the same moment.
                before=len(qry('SELECT id FROM marks WHERE job_id=? AND status="done"',(jid,)))
                render_pending_marks(jid,completed)
                after=len(qry('SELECT id FROM marks WHERE job_id=? AND status="done"',(jid,)))
                if after>before:lastclipat=secs
                # Automatic candidates still use context before and after.
                if len(completed)>=3:
                    center=len(completed)-2
                    central=completed[center]
                    if center not in cutcenters and secs-lastclipat>=95 and central['score']>=MIN_AUTO_SCORE and not qry('SELECT id FROM marks WHERE job_id=? AND status="pending"',(jid,)):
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
        secs=render_pending_marks(jid,completed,final=True)
        # Only auto-select on real signal; do not invent a generic "best moment".
        if secs>=12 and not qry('SELECT id FROM clips WHERE job_id=?',(jid,)):
            strong=sorted(enumerate(completed),key=lambda x:x[1]['score'],reverse=True)
            if strong and strong[0][1]['score']>=MIN_AUTO_SCORE:
                ix,strongest=strong[0]
                try:
                    logjob(jid,'ANALYZING','Analisando melhor momento com contexto')
                    chosen=completed[max(0,ix-1):min(len(completed),ix+2)]
                    render_clip(jid,[Path(x['path']) for x in chosen],strongest['score'],offset=0,seconds=50)
                except Exception as ex:
                    (folder/'render.log').open('a',encoding='utf-8').write(str(ex)+'\n')
        saved=qry('SELECT id FROM clips WHERE job_id=?',(jid,))
        msg='Monitoramento concluído • '+str(len(saved))+' corte(s) salvo(s)' if saved else 'Monitoramento concluído, sem destaque confiável'
        logjob(jid,'DONE' if completed else 'STOPPED',msg,len(completed),round(secs,1))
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
            with LOCK:
                jobs=qry('SELECT * FROM jobs WHERE state="QUEUED" ORDER BY created LIMIT 1')
                if jobs:logjob(jobs[0]['id'],'CONNECTING','Conectando à transmissão')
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
        seek=mime=='video/mp4';begin=0;end=sz-1;status=200
        if seek and self.headers.get('Range'):
            match=re.fullmatch(r'bytes=(\d+)-(\d*)',self.headers['Range'].strip())
            if not match:return self.send_error(416)
            begin=int(match.group(1));end=min(sz-1,int(match.group(2))) if match.group(2) else sz-1
            if begin>=sz or end<begin:return self.send_error(416)
            status=206
        self.send_response(status);self.send_header('Content-Type',mime)
        self.send_header('Cache-Control','no-store')
        if seek:
            self.send_header('Accept-Ranges','bytes')
            if status==206:self.send_header('Content-Range',f'bytes {begin}-{end}/{sz}')
        self.send_header('Content-Length',str(end-begin+1))
        self.send_header('Content-Disposition','inline; filename="'+path.name+'"')
        self.end_headers()
        try:
            with path.open('rb') as f:
                f.seek(begin);remaining=end-begin+1
                while remaining>0:
                    block=f.read(min(256*1024,remaining))
                    if not block:break
                    self.wfile.write(block);remaining-=len(block)
        except (BrokenPipeError,ConnectionResetError):pass

    def do_GET(self):
        path=urlsplit(self.path).path
        if path in ('/','/app.js','/style.css'):
            p=ROOT/'web'/('index.html' if path=='/' else path[1:]);return self.servefile(p,{'/':'text/html; charset=utf-8','/app.js':'text/javascript; charset=utf-8','/style.css':'text/css; charset=utf-8'}[path])
        if path=='/health':return self.out(200,{'ok':True,'name':'CortaLive Next','version':'2.5.0','renderer':'ffmpeg-webcam-detector'})
        if not self.auth():return self.out(401,{'error':'Faça login com a chave do computador'})
        if path=='/api/status':
            jobs=qry('SELECT * FROM jobs ORDER BY created DESC LIMIT 20');clips=qry('SELECT * FROM clips ORDER BY created DESC LIMIT 50')
            layout={x['job_id']:x['camera'] for x in qry('SELECT * FROM layouts')}
            for job in jobs:job['camera']=layout.get(job['id'],'auto')
            marks=qry('SELECT * FROM marks WHERE status IN ("pending","done","error") ORDER BY created DESC LIMIT 120')
            return self.out(200,{'jobs':jobs,'clips':clips,'marks':marks,'total_clips':len(clips),'max_streams':MAX_STREAMS})
        if path=='/api/codespaces/status':
            from . import codespaces_control as cs
            if not self.local_controller_request(cs):
                return self.out(403,{'error':'Controle do Codespaces permitido apenas no Termux local'})
            return self.out(200,cs.state())
        if re.fullmatch(r'/api/clips/[a-f0-9]{32}/video',path):
            cid=path.split('/')[3];c=qry('SELECT * FROM clips WHERE id=?',(cid,),True)
            if not c:return self.out(404,{'error':'Clipe não encontrado'})
            return self.servefile(DATA/'clips'/c['filename'],'video/mp4')
        return self.out(404,{'error':'Rota não encontrada'})
    def local_controller_request(self,cs):
        return cs.enabled() and self.client_address[0] in ('127.0.0.1','::1') and self.auth()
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
        if path in ('/api/codespaces/activate','/api/codespaces/stop'):
            from . import codespaces_control as cs
            if not self.local_controller_request(cs):
                return self.out(403,{'error':'Ação permitida somente no Termux local'})
            try:
                if path.endswith('/stop'):
                    if b.get('confirm') is not True:return self.out(400,{'error':'Confirmação necessária'})
                    return self.out(200,cs.stop())
                if b.get('confirm') is not True:
                    return self.out(400,{'error':'Você precisa confirmar o uso de Codespaces'})
                return self.out(202,cs.activate(create=b.get('create') is True))
            except Exception as ex:return self.out(409,{'error':str(ex)[:220]})
        if path=='/api/jobs':
            try:return self.out(201,create(b.get('url')))
            except ValueError as e:return self.out(400,{'error':str(e)})
        if re.fullmatch(r'/api/jobs/[a-f0-9]{32}/camera',path):
            try:return self.out(200,set_camera(path.split('/')[3],b.get('camera')))
            except ValueError as e:return self.out(409,{'error':str(e)})
        if re.fullmatch(r'/api/jobs/[a-f0-9]{32}/mark',path):
            try:return self.out(201,mark_moment(path.split('/')[3],b.get('note','')))
            except ValueError as e:return self.out(409,{'error':str(e)})
        if re.fullmatch(r'/api/jobs/[a-f0-9]{32}/delete',path):
            try:return self.out(200,delete_job(path.split('/')[3]))
            except ValueError as e:return self.out(409,{'error':str(e)})
        if re.fullmatch(r'/api/jobs/[a-f0-9]{32}/stop',path):
            jid=path.split('/')[3];exe('UPDATE jobs SET stop=1 WHERE id=?',(jid,));return self.out(200,{'ok':True})
        if re.fullmatch(r'/api/clips/[a-f0-9]{32}/rename',path):
            cid=path.split('/')[3]
            title=b.get('title','')
            if not isinstance(title,str) or not 3<=len(title.strip())<=90:
                return self.out(400,{'error':'Título deve ter entre 3 e 90 caracteres'})
            if not qry('SELECT id FROM clips WHERE id=?',(cid,),True):
                return self.out(404,{'error':'Clipe não encontrado'})
            exe('UPDATE clips SET title=? WHERE id=?',(title.strip(),cid))
            return self.out(200,{'ok':True,'title':title.strip()})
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
    for i in range(MAX_STREAMS):
        threading.Thread(target=worker_loop,daemon=True,name=f'cortalive-monitor-{i+1}').start()
    print('CORTALIVE-READY',o.host,o.port,flush=True)
    print('CHAVE_DE_PAREAMENTO:',KEY,flush=True)
    server=http.server.ThreadingHTTPServer((o.host,o.port),Handler)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()
if __name__=='__main__':main()
