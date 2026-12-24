"""Conservative plan for one story with separate bounded processing windows."""
from dataclasses import dataclass
import math,re
from .clip_series import norm,words
from .story_end_review import infer_spoken_end

PROCESS_WINDOW=240
EPS=.001

@dataclass(frozen=True)
class Probe:
    left:float
    right:float
    spans:tuple
    visual:tuple=()


_REACTION_MOVE=re.compile(r'^(?:bom[, ]+)?agora[, ]+(?:(?:mano|galera|beleza)[, ]+)?(?:vamos|bora|eu vou) (?:ver|assistir|abrir)(?: a| o| um| uma)?[ ,]+(.+)$')
_MEDIA_SOURCE=re.compile(r'^(?:pelo|por meio do|no|atraves do) video d[eoas] +(.+)$')
_COMPLETED_RACE=re.compile(r'\b(?:saiu|saimos|saimo|largou|largamos) (?:limpo|limpos|na frente|atras)|\b(?:ganhou|ganhamos|venceu|vencemos|perdeu|perdemos) (?:a |essa |esta )?(?:corrida|disputa|arrancada)\b')
_RACING=re.compile(r'\b(?:larga|largada|largou|carro|carros|corrida|arrancada|tracao|traseira|pneu|motor|segunda|terceira)\b')
_UNCERTAIN=re.compile(r'\b(?:sera|quase|se|ainda|talvez|espera|acho que)\b')
_NOT_NEW=re.compile(r'\b(?:mesmo|mesma|de novo|novamente|continuacao|continua|parte dois|parte 2)\b')


def split_timed_reaction_clauses(a,b,text,tokens):
    """Retain ASR timestamps for a topic switch embedded inside one segment."""
    unchanged=[(a,b,text)]
    if not tokens or len(tokens)>100:return unchanged
    if any(not (a-.3<=x<y<=b+.3) or not isinstance(t,str) for x,y,t in tokens):return unchanged
    if any(tokens[i][0]<tokens[i-1][1]-.06 for i in range(1,len(tokens))):return unchanged
    names=[norm(t).strip(' ,.?!;:') for _,_,t in tokens]
    from .story_watch_exit import APPRAISAL
    if APPRAISAL.search(norm(text)):
        phrases=[]
        for i,n in enumerate(names):
            if n not in ('valeu','vale'):continue
            for j in range(i+2,min(i+5,len(names))+1):
                if APPRAISAL.fullmatch(' '.join(names[i:j])):
                    if j<len(names) and names[j] in ('cara','mano') and tokens[j][1]-tokens[j-1][1]<.65:j+=1
                    phrases.append((i,j));break
        if phrases:
            cuts=sorted({0,len(tokens),*(k for pair in phrases for k in pair)})
            return [(max(a,tokens[i][0]),min(b,tokens[j-1][1]),' '.join(t[2].strip() for t in tokens[i:j]))
                    for i,j in zip(cuts,cuts[1:]) if max(a,tokens[i][0])<min(b,tokens[j-1][1])]
    if len(names)<5:return unchanged
    if _VIEWER_LINK.search(norm(text)):
        for i in range(1,len(names)-1):
            if names[i] not in ('mandou','mandaram','enviou','enviaram'):continue
            if names[i+1] not in ('aqui','isso','o','um'):continue
            cut=i
            while cut>0 and i-cut<3 and names[cut-1] in ('o','oh','cara','mano','galera'):
                cut-=1
            if cut>0:
                stamp=tokens[cut][0]
                if a<stamp<b:
                    return [(a,tokens[cut-1][1],' '.join(t[2].strip() for t in tokens[:cut])),
                            (stamp,b,' '.join(t[2].strip() for t in tokens[cut:]))]
            break

    anchor=next((i for i,n in enumerate(names) if n=='agora' and i+1<len(names) and
                 any(w in ('ver','assistir','abrir') for w in names[i+1:i+6])),None)
    if anchor is None:return unchanged
    media=next((i for i in range(anchor+3,len(names)-2) if names[i:i+2] in (['pelo','video'],['no','video'])),None)
    spans=[]
    boundaries=((0,anchor),(anchor,len(tokens))) if media is None else ((0,anchor),(anchor,media),(media,len(tokens)))
    for i,j in boundaries:
        if i>=j:continue
        phrase=' '.join(x[2].strip() for x in tokens[i:j])
        if i==anchor:phrase=re.sub(r'^agora[?!.,]*','Agora,',phrase,flags=re.I)
        spans.append((max(a,tokens[i][0]),min(b,tokens[j-1][1]),phrase))
    return spans


_HANDOFF_INSIDE=re.compile(r'\bagora[?., !]+(?:mano[,. !]+|galera[,. !]+|beleza[,. !]+)?(?:vamos|bora|eu vou) (?:ver|assistir|abrir)[ ,]+(?P<title>[^.!?]{4,90}?)[, ]+(?:pelo|no) video d[oeas] +(?P<source>[^,.!?]{4,70})')
_TITLE_NOISE={'agora','mano','galera','vamos','ver','assistir','abrir','dos','das','para','pela','pelo','video'}

def align_reaction_candidates(rows,duration,align):
    """Only re-probe an explicit adjacent topic-and-source phrase."""
    def lexical(t):
        return words(norm(t))-_TITLE_NOISE
    for i,(a,b,text) in enumerate(rows):
        if not 0<=a<b<=duration or b-a>18:continue
        compound=_HANDOFF_INSIDE.search(norm(text))
        if not compound:continue
        wanted_title=lexical(compound['title'])
        wanted_source=lexical(compound['source'])
        if not wanted_title or len(wanted_source)<2:continue
        # At most one local re-decode per closed 55 second probe.
        lo=max(0.,b-15.);hi=min(duration,b+3.)
        if hi-lo<8:return rows
        short=[]
        for x,y,phrase in align(lo,hi):
            aa,bb=float(x)+lo,float(y)+lo
            if lo<=aa<bb<=hi:short.append((aa,bb,phrase))
        for j,(x,y,txt) in enumerate(short[:-1]):
            next_x,next_y,next_txt=short[j+1]
            move=_REACTION_MOVE.match(norm(txt))
            media=_MEDIA_SOURCE.match(norm(next_txt))
            if not (move and media and a-.3<=x<b and 0<=next_x-y<=3.):continue
            moved=lexical(move[1])
            title_equal=bool(wanted_title & moved)
            if not title_equal:
                # Common local ASR variant drops/adds only one final letter.
                title_equal=any(min(len(u),len(v))>=6 and abs(len(u)-len(v))==1
                                and (u.startswith(v) or v.startswith(u)) for u in wanted_title for v in moved)
            if not title_equal or len(wanted_source & lexical(media[1]))<2:continue
            # Retain all original pre-transition evidence, drop only the mixed
            # parent segment, and install the two independently timed clauses.
            return [*rows[:i],(x,y,txt),(next_x,next_y,next_txt),*(r for r in rows[i+1:] if r[0]>=next_y)]
        return rows
    return rows

def race_reaction_handoff(spans,duration):
    """An explicit new video plus completed past action, never a pause alone."""
    clean=sorted((a,b,norm(t).strip()) for a,b,t in spans if 0<=a<b<=duration)
    for i,(a,b,t) in enumerate(clean[1:-1],1):
        nxt=clean[i+1]
        move=_REACTION_MOVE.match(t)
        src=_MEDIA_SOURCE.match(nxt[2])
        if a<32 or duration-a<15 or not 0<=nxt[0]-b<=3 or not move or not src:
            continue
        if _NOT_NEW.search(move[1]) or len(words(move[1]))<2 or len(words(src[1]))<2:
            continue
        past=[line for _,z,line in clean[:i] if a-26<=z<=a]
        if sum(bool(_RACING.search(line)) for line in past)<2:
            continue
        if any(_COMPLETED_RACE.search(line) and not _UNCERTAIN.search(line) for line in past):
            return round(a,3)
    return None

_VIEWER_LINK=re.compile(r'\b(?:mandou|mandaram|enviou|enviaram|me mandou) (?:aqui|isso|o link|um link)\b')
_SEE=re.compile(r'\b(?:vamos|bora|deixa eu) (?:ver|abrir|olhar|conferir)\b')
_PRICE=re.compile(r'\b\d{1,3}\s+mil\b')
_MILEAGE=re.compile(r'\b\d{1,3}\s+mil\s*(?:km|quilometros)\b')

def listing_voice(spans):
    clean=sorted((float(a),float(b),norm(t)) for a,b,t in spans)
    for i,(a,b,text) in enumerate(clean):
        if not _VIEWER_LINK.search(text):continue
        nearby=[x for x in clean[i:i+6] if x[0]<=a+21]
        speech=' '.join(x[2] for x in nearby)
        if not _SEE.search(speech) or not _MILEAGE.search(speech):continue
        if not _PRICE.search(_MILEAGE.sub(' ',speech)):continue
        # Real timing is refined from the short word-timestamp pass separately.
        return a,b
    return None

def listing_handoff(spans,visual):
    evidence=listing_voice(spans)
    if evidence is None:return None
    a,b=evidence
    screens=sorted((t,k) for t,k in visual if isinstance(t,(int,float)) and math.isfinite(t)
                   and k in ('video','messages','listing'))
    if len(screens)>28 or not screens:return None
    old=[t for t,k in screens if k=='video' and a-12<=t<a-3]
    preview=[t for t,k in screens if k=='messages' and a-7<=t<=a+5]
    new=[t for t,k in screens if k=='listing' and a+3<=t<=a+22]
    if not old or len(preview)<2 or len(new)<3:return None
    old_tail=[t for t in old if t<preview[0]]
    if (not old_tail or max(old_tail)>preview[0] or preview[-1]-preview[0]<2
          or new[0]<=preview[-1] or new[-1]-new[0]<5):return None
    if any(k=='video' and preview[0]<t<new[-1] for t,k in screens):return None
    return a



GOAL=re.compile(r'\b(?:eu )?(?:quero|to querendo|estou querendo) (?:comprar|procurar|achar) (?:um |uma |o |a )?(?:carro|projeto)\b')
END_NOTE=re.compile(r'\b(?:deus te (?:aben[bç]oe|ilumine)|que te ilum\w*|acredito em voce|parabens pelo trabalho|ficou muito bem feit[oa])\b')
SITE=re.compile(r'\b(?:tem (?:esse|este|um) site|vou abrir (?:esse|este|um|o) site|vamos ver os anuncios)\b')
NEXT=re.compile(r'\b(?:filtrar|anuncios|marketplace|esta vendido|preco|quilometragem)\b')
def detect_report_exit(rows,frames):
    if len(rows)>50 or len(frames)>28:return None
    rows=sorted((float(a),float(b),norm(t)) for a,b,t in rows if isinstance(t,str) and math.isfinite(a) and math.isfinite(b) and 0<=a<b)
    frames=sorted((float(t),k) for t,k in frames if math.isfinite(t) and 0<=t and k in ('report','browser'))
    for a,b,t in rows:
        if not GOAL.search(t):continue
        before=' '.join(line for x,y,line in rows if a-24<=y<=a)
        after=' '.join(line for x,y,line in rows if a<=x<=a+41)
        if not (END_NOTE.search(before) and SITE.search(after) and NEXT.search(after)):continue
        pr=[x for x,k in frames if k=='report' and a-24<=x<=a+2]
        post=[x for x,k in frames if k=='browser' and a<=x<=a+42]
        if len(pr)<3 or len(post)<3:continue
        if pr[-1]-pr[0]<6 or post[0]<=pr[-1] or post[-1]-post[0]<12:continue
        if any(k=='report' and post[0]<x<post[-1] for x,k in frames):continue
        return a
    return None



def confirmed_end(probes,story_start,available):
    if not(math.isfinite(story_start) and math.isfinite(available) and 0<=story_start<available):return None
    choices=[]
    for p in probes:
        if not (story_start<=p.left<p.right<=available and p.right-p.left<=120):continue
        base=p.left-story_start
        spans=[(base+a,base+b,text) for a,b,text in p.spans
               if 0<=a<b<=p.right-p.left and isinstance(text,str)]
        # Translate this exact probe's observations into story time, never
        # concatenate unrelated probe transcripts or invent silence evidence.
        listing=listing_handoff(tuple((a-base,b-base,text) for a,b,text in spans),p.visual)
        report=detect_report_exit(tuple((a-base,b-base,text) for a,b,text in spans),p.visual)
        from .story_watch_exit import watch_exit
        watch=watch_exit(tuple((a-base,b-base,text) for a,b,text in spans),p.visual)
        from .story_fade_exit import fade_exit
        fade=fade_exit(tuple((a-base,b-base,text) for a,b,text in spans),p.visual)
        from .story_showcase import showcase_exit
        showcase=showcase_exit(tuple((a-base,b-base,text) for a,b,text in spans),p.visual)
        endings=(base+showcase if showcase is not None else None,base+fade if fade is not None else None,base+watch if watch is not None else None,base+report if report is not None else None,infer_spoken_end(spans,available-story_start),race_reaction_handoff(spans,available-story_start),
                 base+listing if listing is not None and p.right-p.left-listing>=22 else None)
        result=min((end for end in endings if end is not None),default=None)
        if result is not None and p.left<story_start+result<p.right:
            choices.append(round(story_start+result,3))
    return min(choices) if choices else None

def render_windows(left,right):
    if not (math.isfinite(left) and math.isfinite(right) and 0<=left<right):raise ValueError('Janela inválida')
    cursor=left
    while cursor<right:
        end=min(right,cursor+PROCESS_WINDOW)
        if 0<right-end<5 and end-cursor>=10:end=right-5
        if end<=cursor:raise ValueError('Precisão inválida')
        yield cursor,end
        cursor=end

def contiguous(blocks,left,right):
    if not (math.isfinite(left) and math.isfinite(right) and 0<=left<right):return False
    cursor=left;connection=None
    for a,b,k in blocks:
        if not (math.isfinite(a) and math.isfinite(b) and 0<=a<b):return False
        if b<=cursor:continue
        if a>cursor+EPS or not k or k=='unavailable' or (connection is not None and connection!=k):return False
        connection=k;cursor=b
        if cursor>=right-EPS:return True
    return False


def _probe_video(path):
    import json,subprocess
    fields='format=duration:stream=codec_type,codec_name,width,height,pix_fmt,r_frame_rate,time_base,sample_rate,channels'
    info=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries',fields,'-of','json',str(path)],timeout=40))
    duration=float(info['format']['duration'])
    streams=info['streams']
    if not math.isfinite(duration) or duration<=0 or sorted(s['codec_type'] for s in streams) not in (['video'],['audio','video']):
        raise ValueError('Faixas ou duração inválidas')
    keys=('codec_type','codec_name','width','height','pix_fmt','r_frame_rate','time_base','sample_rate','channels')
    profile=tuple(tuple(s.get(k) for k in keys) for s in streams)
    return duration,profile


def render_one_story(output,left,right,render_window,*,reserve_bytes,stop=lambda:False):
    """Render private bounded windows, then expose exactly one verified file.

    No work file is registered as a clip. The caller must separately commit
    this file's original, confirmed story window into its own delivery ledger.
    """
    from pathlib import Path
    import os,shutil,stat,subprocess,tempfile
    output=Path(output)
    if output.exists() or output.is_symlink():raise FileExistsError(output)
    if output.suffix.lower()!='.mp4' or not output.parent.is_dir():raise ValueError('Destino inválido')
    if not isinstance(reserve_bytes,int) or reserve_bytes<0:raise ValueError('Reserva inválida')
    if not callable(render_window):raise TypeError('Renderizador inválido')
    root=output.parent.resolve()
    with tempfile.TemporaryDirectory(prefix='.story-private-',dir=root) as scratch:
        d=Path(scratch); profile=None; manifest=[]; total_bytes=0
        for index,(a,b) in enumerate(render_windows(left,right)):
            if stop():raise InterruptedError('História cancelada')
            if shutil.disk_usage(d).free<=reserve_bytes:raise OSError('Reserva mínima de espaço em disco')
            path=d/f'part-{index:06d}.mp4'
            render_window(a,b,path)
            st=path.lstat()
            if not stat.S_ISREG(st.st_mode) or path.resolve().parent!=d:raise ValueError('Parte inválida')
            duration,current=_probe_video(path)
            if abs(duration-(b-a))>.3 or (profile is not None and profile!=current):
                raise ValueError('Parte não contínua ou formato diferente')
            profile=current;total_bytes+=st.st_size
            manifest.append(f"file '{path.name}'\n")
        if stop():raise InterruptedError('História cancelada')
        if shutil.disk_usage(d).free<reserve_bytes+total_bytes:raise OSError('Reserva mínima de espaço em disco')
        (d/'parts.txt').write_text(''.join(manifest),encoding='ascii')
        staged=d/'complete.mp4'
        subprocess.run(['ffmpeg','-nostdin','-v','error','-f','concat','-safe','1','-i','parts.txt',
                        '-c','copy','-movflags','+faststart',staged.name],cwd=d,
                       stdin=subprocess.DEVNULL,check=True,timeout=max(90.,(right-left)*.25))
        elapsed,actual=_probe_video(staged)
        if abs(elapsed-(right-left))>max(.4,len(manifest)*.08) or actual!=profile:
            raise ValueError('Validação da história final falhou')
        if stop():raise InterruptedError('História cancelada')
        with staged.open('rb') as f:os.fsync(f.fileno())
        # Same filesystem: atomic first link, refuses existing destinations.
        os.link(staged,output)
        fd=os.open(root,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(fd)
        finally:os.close(fd)
    return elapsed

def fit_transport(path,quota,*,stop=lambda:False,reserve_bytes=0):
    """Keep one complete private MP4, lowering bitrate only if necessary."""
    from pathlib import Path
    import os,shutil,subprocess,tempfile,time
    path=Path(path)
    size=path.stat().st_size
    if not size or quota<=0:raise ValueError('Tamanho de transporte inválido')
    if size<=quota:return
    duration,streams=_probe_video(path)
    audio=any(row[0]=='audio' for row in streams)
    bitrate=(int(quota*.90*8/duration)-(64000 if audio else 0))//1000
    if bitrate<180:raise ValueError('História inteira não cabe no transporte com qualidade mínima; original preservado')
    if shutil.disk_usage(path.parent).free<reserve_bytes+quota:
        raise ValueError('Sem espaço para o arquivo de entrega; original preservado')
    if stop():raise InterruptedError('Entrega cancelada')
    fd,temp=tempfile.mkstemp(prefix='.delivery-',suffix='.mp4',dir=path.parent)
    os.close(fd)
    try:
        cmd=['ffmpeg','-loglevel','error','-nostdin','-y','-threads','2','-i',str(path),
             '-map','0:v:0','-map','0:a:0?','-c:v','libx264','-preset','veryfast',
             '-threads','2','-b:v',f'{bitrate}k','-maxrate',f'{bitrate}k',
             '-bufsize',f'{max(64,bitrate)}k','-c:a','aac','-b:a','64k','-movflags','+faststart',temp]
        with subprocess.Popen(cmd,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL) as proc:
            deadline=time.monotonic()+max(90.,duration*3.)
            while proc.poll() is None:
                if stop() or time.monotonic()>deadline:
                    proc.kill()
                    proc.wait()
                    raise InterruptedError('Entrega inteira cancelada ou adiada')
                time.sleep(.2)
            if proc.returncode:raise ValueError('Não foi possível preparar a entrega inteira')
        elapsed,tr=_probe_video(temp)
        before=tuple((s[0],s[2],s[3]) for s in streams)
        after=tuple((s[0],s[2],s[3]) for s in tr)
        if before!=after or abs(elapsed-duration)>.15 or not 0<os.stat(temp).st_size<=quota:
            raise ValueError('Entrega não preservou a história inteira dentro do tamanho aceito')
        if stop():raise InterruptedError('Entrega cancelada')
        os.replace(temp,path)
    finally:
        Path(temp).unlink(missing_ok=True)
