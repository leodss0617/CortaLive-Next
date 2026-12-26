"""Durable, bounded cursor for independently observed story evidence."""
from dataclasses import dataclass,asdict,replace
from pathlib import Path
import json,math,os,re,tempfile,fcntl
from contextlib import contextmanager
from .story_single import Probe,confirmed_end,norm
from .context_v27 import MAX_STORY_SECONDS

PROBE=55.
STRIDE=35.
LOOKAHEAD=7.

@dataclass(frozen=True)
class Cursor:
    left:float
    cursor:float
    connection:str
    score:float
    clip_id:str
    end:float|None=None
    proof:tuple=()
    terminal_review:float|None=None
    visual:tuple=()
    not_before:float|None=None
    bounded:bool=False

@contextmanager
def _lock(path):
    flags=os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW
    fd=os.open(str(path)+'.lock',flags,0o600)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX)
        yield
    finally:os.close(fd)

def _write(path,state):
    path=Path(path)
    fd,tmp=tempfile.mkstemp(prefix='.story-checkpoint-',dir=path.parent)
    try:
        with os.fdopen(fd,'w',encoding='utf8') as f:
            json.dump({'v':1,**asdict(state)},f,allow_nan=False)
            f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
        fd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(fd)
        finally:os.close(fd)
    finally:Path(tmp).unlink(missing_ok=True)

def load(path):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,encoding='utf8') as f:
        doc=json.loads(f.read(16385))
    if doc.pop('v',None)!=1:raise ValueError('Versão desconhecida')
    d=Cursor(**dict(doc,proof=tuple(tuple(x) for x in doc['proof']),visual=tuple(tuple(x) for x in doc.get('visual',()))))
    if (not all(math.isfinite(x) for x in (d.left,d.cursor,d.score)) or not 0<=d.left<=d.cursor or not 0<=d.score<=100
         or not re.fullmatch(r'connection_[0-9]+',d.connection)
         or not re.fullmatch(r'[a-f0-9]{32}',d.clip_id)
         or (d.terminal_review is not None and (not math.isfinite(d.terminal_review) or d.terminal_review<d.left))
         or (d.not_before is not None and (not math.isfinite(d.not_before) or d.not_before<d.left or (d.end is not None and d.end<d.not_before)))
         or type(d.bounded) is not bool
         or (d.bounded and (d.end is None or all(abs(d.end-d.left-cap)>.002 for cap in (480.,600.)) or bool(d.proof)))
         or (d.end is not None and (not math.isfinite(d.end) or d.end<=d.left or (not d.proof and not d.bounded)))):
        raise ValueError('História inválida')
    return d

def open_story(path,left,connection,score,clip_id,*,not_before=None,review_from=None):
    path=Path(path)
    if (not math.isfinite(left) or left<0 or not math.isfinite(score) or not 0<=score<=100
         or not re.fullmatch(r'connection_[0-9]+',connection) or not re.fullmatch(r'[a-f0-9]{32}',clip_id)):
        raise ValueError('História inválida')
    with _lock(path):
        try:return load(path)
        except FileNotFoundError:pass
        at=left if review_from is None else float(review_from)
        if not math.isfinite(at) or at<left or (not_before is None and at!=left) or (not_before is not None and (not math.isfinite(not_before) or not left<=at<=not_before)):
            raise ValueError('Limite de continuidade inválido')
        state=Cursor(left,at,connection,score,clip_id,not_before=not_before)
        _write(path,state)
        return state

def next_probe(state,available,connection,*,terminal=False):
    if state.end is not None or state.connection!=connection or not math.isfinite(available):
        return None
    lookahead=65. if state.not_before is not None else LOOKAHEAD
    if available>=state.cursor+PROBE+lookahead or (terminal and state.not_before is not None and available>=state.cursor+PROBE):return state.cursor,state.cursor+PROBE
    if terminal and available-state.left>=42. and state.terminal_review!=available:
        return max(state.left,available-PROBE),available
    return None

def observe(path,state,window,spans,available,*,terminal=False,visual=(),support=None):
    path=Path(path)
    with _lock(path):
        if load(path)!=state:raise ValueError('Checkpoint de história mudou')
        regular=next_probe(state,available,state.connection)
        if state.not_before is not None and terminal and available>=state.cursor+PROBE:regular=(state.cursor,state.cursor+PROBE)
        if next_probe(state,available,state.connection,terminal=terminal)!=window:
            raise ValueError('Sondagem pulou um trecho')
        if len(spans)>64 or sum(len(t) for _,_,t in spans if isinstance(t,str))>11000 or any(not isinstance(t,str) or len(t)>250 for a,b,t in spans):
            raise ValueError('Sondagem inválida')
        p=Probe(*window,tuple(tuple(x) for x in spans),tuple(visual))
        end=confirmed_end((p,),state.left,available)
        if support is not None:
            from .story_single import detect_report_exit
            from .story_watch_exit import watch_exit
            if not (state.left<=support.left<=p.right and p.left<=support.right<=available
                    and support.right-support.left<=85 and len(support.spans)<=50 and
                    len(support.visual)<=28 and sum(len(t) for _,_,t in support.spans)<=6500):
                raise ValueError('Contexto secundário fora da sondagem')
            report=detect_report_exit(support.spans,support.visual)
            watch=watch_exit(support.spans,support.visual)
            from .story_fade_exit import fade_exit
            fade=fade_exit(support.spans,support.visual)
            from .story_showcase import showcase_exit
            showcase=showcase_exit(support.spans,support.visual) if state.not_before is not None else None
            candidate=min((v for v in (report,watch,fade,showcase) if v is not None),default=None)
            exact=confirmed_end((support,),state.left,available)
            back=12.
            # A late browse remark may request corroboration of the prior
            # appraisal, but only while the proven screen persistence overlaps
            # the active primary probe. Old material cannot seed a new story.
            if watch is not None and candidate==watch and any(k=='browse' and
                   p.left<=support.left+t<=p.left+12 for t,k in support.visual):
                back=23.
            if (candidate is not None and exact is not None and abs((support.left+candidate)-exact)<.002
                    and p.left-back<=exact<=p.right+(50 if showcase is not None and candidate==showcase else 12) and (end is None or exact<end)):
                p=support;end=exact
        if end is not None and state.not_before is not None and end<state.not_before:end=None
        if end is not None:
            result=replace(state,end=end,proof=((p.left,p.right),*p.spans),visual=p.visual)
        elif regular is None:
            result=replace(state,terminal_review=available)
        else:
            result=replace(state,cursor=state.cursor+STRIDE)
        _write(path,result)
        return result

def limit_story(path,state,available):
    """Durably bound a still-open story; not a semantic ending or a proof."""
    from .context_v27 import MAX_STORY_SECONDS
    edge=state.left+MAX_STORY_SECONDS
    if not math.isfinite(available) or available<edge or (state.end is not None and state.end<=edge):return state
    with _lock(path):
        if load(path)!=state:raise ValueError('Checkpoint de história mudou')
        result=replace(state,end=edge,proof=(),visual=(),bounded=True,not_before=None if state.not_before is not None and state.not_before>edge else state.not_before)
        _write(path,result)
        return result

def finish_probe(state):
    if state.end is None or state.bounded:return None
    window,*spans=state.proof
    return Probe(*window,tuple(spans),state.visual)

def listing_screens(segments,left,duration,anchor):
    """Coarse, bounded independent screen timing; no inference from silence."""
    import subprocess,numpy as np
    first=max(0,anchor-12)
    span=min(duration-first,38)
    if span<21:return ()
    timeline=[]; at=0.
    for row in segments:
        end=at+float(row['dur'])
        if end>left+first and at<left+first+span:
            timeline.append((at,end,row['path']))
        at=end
        if at>=left+first+span:break
    observed=[];stride=200*112*3
    for i in range(min(19,math.ceil(span/2))):
        target=left+first+i*2
        source=next(((a,p) for a,b,p in timeline if a<=target<b),None)
        if source is None:continue
        origin,path=source
        try:
            r=subprocess.run(['ffmpeg','-v','error','-nostdin','-ss',f'{target-origin:.5f}','-threads','1',
                              '-i',str(path),'-frames:v','1','-an','-vf','scale=200:112',
                              '-pix_fmt','rgb24','-threads','1','-f','rawvideo','pipe:1'],
                             capture_output=True,timeout=4)
        except subprocess.TimeoutExpired:continue
        if r.returncode or len(r.stdout)!=stride:continue
        img=np.frombuffer(r.stdout,dtype=np.uint8).reshape(112,200,3)
        body=img[11:102,24:192,:]
        gray=(body[:,:,0].astype(np.uint16)*3+body[:,:,1].astype(np.uint16)*6+body[:,:,2])//10
        white=float((gray>230).mean());dark=float((gray<45).mean())
        right_white=float((gray[:,104:]>230).mean())
        strip=img[0:15,25:190,:].astype(np.int16)
        purple=float(((strip[:,:,2]>95)&(strip[:,:,0]>70)&(strip[:,:,2]-strip[:,:,1]>22)&(strip[:,:,0]-strip[:,:,1]>10)).mean())
        if .40<white<.88 and dark<.24 and right_white>.45:
            mode='listing'
        elif dark>.74 and white<.055 and purple>.006:
            mode='messages'
        elif .12<dark<.73 and white<.32 and purple<.024:
            mode='video'
        else:continue
        observed.append((round(first+2*i,3),mode))
    return tuple(observed)



def report_screens(segments,left,right,center,cancel_event=None):
    import numpy as np,subprocess
    first=max(left,center-24)
    last=min(right,center+42)
    timeline=[];at=0.
    for row in segments:
        end=at+float(row['dur'])
        if end>first and at<last:timeline.append((at,end,row['path']))
        at=end
        if at>=last:break
    observed=[]
    for i in range(min(24,math.ceil((last-first)/3.))):
        if cancel_event and cancel_event.is_set():return ()
        target=first+3*i
        source=next(((a,p) for a,b,p in timeline if a<=target<b),None)
        if source is None:continue
        origin,path=source
        try:
            blob=subprocess.run(['ffmpeg','-v','error','-nostdin','-ss',f'{target-origin:.5f}','-threads','1',
                                 '-i',str(path),'-frames:v','1','-an','-vf','scale=240:136',
                                 '-pix_fmt','rgb24','-threads','1','-f','rawvideo','pipe:1'],
                                capture_output=True,timeout=4).stdout
        except subprocess.TimeoutExpired:continue
        if len(blob)!=240*136*3:continue
        img=np.frombuffer(blob,np.uint8).reshape(136,240,3).astype(np.int16)
        red,green,blue=img[:,:,0],img[:,:,1],img[:,:,2]
        gray=((red.astype(np.int32)*77+green.astype(np.int32)*150+blue.astype(np.int32)*29)//256)
        cyan=(blue>110)&(green>70)&(blue-red>22)&(green-red>15)
        purple=(blue>95)&(red>70)&(blue-green>22)&(red-green>10)
        occupancy=cyan[106:131,2:153].mean(axis=1)
        y=int(np.argmax(occupancy)); color=float(occupancy[y])
        shape=color-float(np.median(occupancy))
        white=float((gray[106:131,2:153]>135).mean(axis=1).max())
        chrome=float(purple[:18,20:230].mean())
        dark=float((gray[10:122,26:228]<48).mean())
        if color>.46 and shape>.11 and white>.82 and 110<=y+106<=124 and chrome<.03 and dark<.34:mode='report'
        elif color<.28 and (chrome>.06 or dark>.56):mode='browser'
        else:continue
        observed.append((round(target-left,3),mode))
    return tuple(observed)


def report_support(engine,jid,segments,state,probe_left,probe_right,center,available,scratch,cancel_event,*,independent_goal=False):
    import subprocess,wave
    from . import context_v27
    from .story_single import contiguous,GOAL,detect_report_exit
    left=max(state.left,center-36.);right=min(available,center+40.)
    if right-left<53 or right<center+39:return None
    blocks=[];at=0.
    for seg in segments:
        end=at+float(seg['dur'])
        blocks.append((at,end,seg.get('connection')))
        at=end
        if at>=right:break
    if not contiguous(blocks,left,right):return None
    source=context_v27.story_slice(segments,left,right)
    if not source:return None
    files,offset,duration=source
    folder=(engine.DATA/'sessions'/jid).resolve()
    if any(p.is_symlink() or not p.resolve(strict=True).is_relative_to(folder) for p in files):return None
    path=scratch/'report.txt'
    path.write_text(''.join("file '"+str(p.resolve()).replace("'","'\\''")+"'\n" for p in files))
    out=scratch/'report.wav'
    args=['ffmpeg','-v','error','-nostdin','-threads','1','-f','concat','-safe','0','-i',str(path),
          '-ss',f'{offset:.6f}','-t',f'{duration:.6f}','-vn','-ac','1','-ar','16000',str(out)]
    if subprocess.run(args,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=25).returncode:return None
    with wave.open(str(out),'rb') as w:
        if (w.getnchannels(),w.getframerate(),w.getsampwidth())!=(1,16000,2) or abs(w.getnframes()/16000-duration)>.18:return None
    rows=tuple(x[:3] for x in engine.transcribe(out,jid=jid,cancel_event=cancel_event))
    if engine.TRANSCRIPTION_LAST_ERROR or not rows or any(len(x[2])>250 for x in rows):return None
    from .story_single import GOAL
    old=next(((x,y,text) for x,y,text in rows if left+x<=center+10 and center-10<=left+y and GOAL.search(norm(text))),None)
    if old is None or (cancel_event and cancel_event.is_set()):return None
    # The long ASR may merge the departing thought with the new intention
    # inside one sentence. Re-time independently from the same original PCM.
    align_center=round(left+old[1]-1.4)
    lo=max(0.,align_center-left-14.);hi=min(duration,align_center-left+4.)
    short=scratch/'report-align.wav'
    with wave.open(str(out),'rb') as source:
        seek=round(16000*lo);source.setpos(seek)
        chunk=source.readframes(round(16000*hi)-seek)
    with wave.open(str(short),'wb') as dst:
        dst.setparams((1,2,16000,0,'NONE','not compressed'));dst.writeframes(chunk)
    exact=next((lo+x for x,y,text in engine.transcribe(short,jid=jid,cancel_event=cancel_event,story_words=True)
                if re.search(r'\bqu(?:e|ei)ro (?:comprar|procurar|achar) (?:um |uma |o |a )?(?:carro|projeto)\b',norm(text))
                and old[0]-.2<=lo+x<old[1] and abs(left+lo+x-center)<8),None)
    if cancel_event and cancel_event.is_set():return None
    # Independent codec decode into frame bytes. Timings share the same
    # continuous source interval, not fabricated OCR or a guessed deadline.
    frames=report_screens(segments,left,right,center,cancel_event)
    if exact is None or engine.TRANSCRIPTION_LAST_ERROR:
        if not independent_goal:return None
        # If the short decode misses words, only accept the bracket when both
        # full independent ASR passes recognized the same first-person goal.
        # The first browser frame must fall inside the mixed voice interval.
        from .story_single import END_NOTE
        preceding=[x for x,y,text in rows if y<=old[0] and old[0]-24<=y and END_NOTE.search(norm(text))]
        real_switch=next((t for t,k in frames if k=='browser' and old[0]<=t<old[1] and abs(left+t-center)<=6),None)
        if not preceding or real_switch is None or not any(k=='report' and real_switch-17<=t<real_switch-2 for t,k in frames):return None
        exact=real_switch
    rows=tuple((round(exact,3),y,text) if (x,y,text)==old else (x,y,text) for x,y,text in rows)
    end=detect_report_exit(rows,frames)
    if end is None or abs(left+end-center)>12:return None
    return Probe(left,right,rows,frames)




def watch_support(engine,jid,segments,state,center,available,scratch,cancel_event=None):
    """Require observed player -> durable thumbnail grid and independent PT-BR speech."""
    import subprocess,numpy as np,wave
    from . import context_v27
    from .story_watch_exit import label_frame,watch_exit
    from .story_single import contiguous
    left=max(state.left,center-34.);right=min(available,center+47.)
    if right-left<63 or right-center<36:return None
    blocks=[];at=0.
    for seg in segments:
        end=at+float(seg['dur']);blocks.append((at,end,seg.get('connection')));at=end
        if at>=right:break
    if not contiguous(blocks,left,right):return None
    folder=(engine.DATA/'sessions'/jid).resolve()
    def input_for(a,b,name):
        source=context_v27.story_slice(segments,a,b)
        if not source:return None
        files,offset,duration=source
        if any(p.is_symlink() or not p.resolve(strict=True).is_relative_to(folder) for p in files):return None
        manifest=scratch/name
        manifest.write_text(''.join("file '"+str(p.resolve()).replace("'","'\\''")+"'\n" for p in files))
        return ['ffmpeg','-v','error','-nostdin','-threads','1','-f','concat','-safe','0','-i',str(manifest),
                '-ss',f'{offset:.6f}','-t',f'{duration:.6f}'],duration
    info=input_for(left,right,'watch-screen.txt')
    if not info:return None
    args,duration=info
    try:
        result=subprocess.run(args+['-an','-frames:v','27','-vf','fps=1/3:round=up,scale=240:135',
                             '-pix_fmt','rgb24','-threads','1','-f','rawvideo','pipe:1'],
                              capture_output=True,timeout=24)
    except subprocess.TimeoutExpired:return None
    width=240*135*3
    if result.returncode or len(result.stdout)%width or (cancel_event and cancel_event.is_set()):return None
    visual=tuple((float(i//width*3),k) for i in range(0,len(result.stdout),width)
                 if (k:=label_frame(np.frombuffer(result.stdout[i:i+width],np.uint8).reshape(135,240,3))))
    transitions=[]
    for i,(t,k) in enumerate(visual):
        if (k=='browse' and abs(left+t-center)<=16 and i and visual[i-1][1]=='watch'
              and 0<t-visual[i-1][0]<=7 and any(x>=t+30 and q=='browse' for x,q in visual)):
            transitions.append(t)
    if not transitions:return None
    first=transitions[0]
    lo=max(left,left+first-19.);hi=min(right,left+first+9.)
    speech=input_for(lo,hi,'watch-voice.txt')
    if not speech:return None
    args,duration=speech;out=scratch/'watch-voice.wav'
    try:
        r=subprocess.run(args+['-vn','-ac','1','-ar','16000',str(out)],capture_output=True,timeout=15)
    except subprocess.TimeoutExpired:return None
    if r.returncode or not out.is_file():return None
    with wave.open(str(out),'rb') as voice:
        if (voice.getnchannels(),voice.getsampwidth(),voice.getframerate())!=(1,2,16000) or abs(voice.getnframes()/16000-duration)>.18:return None
    spans=tuple((a+lo-left,b+lo-left,t) for a,b,t,*_ in engine.transcribe(out,jid=jid,cancel_event=cancel_event,story_words=True))
    if engine.TRANSCRIPTION_LAST_ERROR or (cancel_event and cancel_event.is_set()):return None
    end=watch_exit(spans,visual)
    if end is None or abs(left+end-center)>15:return None
    return Probe(left,right,spans,visual)


def review_closed_audio(engine,jid,segments,checkpoint,available,connection,cancel_event=None,*,terminal=False):
    """Review one bounded, continuously captured PCM window outside the capture loop."""
    from . import context_v27
    from .story_single import contiguous
    import subprocess,wave
    state=load(checkpoint)
    window=next_probe(state,available,connection,terminal=terminal)
    if window is None or (cancel_event and cancel_event.is_set()):return state
    left,right=window
    blocks=[];at=0.
    for seg in segments:
        end=at+float(seg['dur'])
        blocks.append((at,end,seg.get('connection')))
        at=end
        if at>=right:break
    if not contiguous(blocks,left,right):return state
    view=context_v27.story_slice(segments,left,right)
    if view is None:return state
    files,offset,duration=view
    folder=(engine.DATA/'sessions'/jid).resolve()
    if any(p.is_symlink() or not p.resolve(strict=True).is_relative_to(folder) for p in files):
        raise ValueError('Áudio fora da sessão de captura')
    # Use bounded scratch and the same heavy work gate as the renderer.
    tmp=engine.DATA/'temp'
    tmp.mkdir(exist_ok=True)
    with engine._render_resource_slot(jid,cancel_event),tempfile.TemporaryDirectory(prefix='.story-audio-',dir=tmp) as d:
        d=Path(d)
        def escape(p):return str(p.resolve()).replace('\\','/').replace("'","'\\''")
        inputs=d/'sources.txt'
        inputs.write_text(''.join("file '"+escape(p)+"'\n" for p in files),encoding='utf8')
        out=d/'speech.wav'
        r=subprocess.run(['ffmpeg','-v','error','-nostdin','-threads','1','-f','concat','-safe','0','-i',str(inputs),
                          '-ss',f'{offset:.6f}','-t',f'{duration:.6f}','-vn','-ac','1','-ar','16000',str(out)],
                         stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=30)
        if r.returncode or not out.is_file():return state
        with wave.open(str(out),'rb') as w:
            if (w.getnchannels(),w.getframerate(),w.getsampwidth())!=(1,16000,2) or abs(w.getnframes()/16000-duration)>.18:
                return state
        spans=engine.transcribe(out,jid=jid,cancel_event=cancel_event)
        if engine.TRANSCRIPTION_LAST_ERROR or (cancel_event and cancel_event.is_set()):return state
        from .story_single import align_reaction_candidates,listing_voice,_VIEWER_LINK,GOAL
        def align(a,b):
            if cancel_event and cancel_event.is_set():return []
            short=d/'phrase.wav'
            with wave.open(str(out),'rb') as original:
                original.setpos(round(16000*a))
                chunk=original.readframes(round(16000*b)-original.tell())
            with wave.open(str(short),'wb') as dst:
                dst.setparams((1,2,16000,0,'NONE','not compressed'))
                dst.writeframes(chunk)
            proof=engine.transcribe(short,jid=jid,cancel_event=cancel_event,story_words=True)
            return [] if engine.TRANSCRIPTION_LAST_ERROR else proof
        spans=align_reaction_candidates([r[:3] for r in spans],duration,align)
        visual=()
        verbal=listing_voice(spans)
        if verbal:
            start,stop=verbal
            lower=max(0.,start-5.);upper=min(duration,start+14.)
            if upper-lower>=11:
                exact=next(((round(x+lower,3),round(y+lower,3),t) for x,y,t in align(lower,upper)
                            if _VIEWER_LINK.search(norm(t)) and abs(x+lower-start)<=7),None)
                if exact is not None:
                    # Preserve downstream offer detail; only exact time replaces the coarse ASR anchor.
                    spans=[(exact[0],b,text) if a==start and exact[0]<b else (a,b,text)
                           for a,b,text in spans]
                    visual=listing_screens(segments,left,duration,exact[0])
        if cancel_event and cancel_event.is_set():return state
        support=None
        from .story_single import SITE,NEXT
        centers=[(left+start,True) for start,end,text in spans if GOAL.search(norm(text))]
        # Whisper may omit the brief goal when it falls near a probe edge.
        # A concrete site plus a browsing action can request the same longer
        # analysis; neither of these alone constitutes endpoint evidence.
        for start,end,text in spans:
            if SITE.search(norm(text)) and NEXT.search(' '.join(norm(v) for x,y,v in spans if start<=x<=start+17)):
                centers.append((left+start-14.,False))
                break
        for center,independent_goal in centers[:2]:
            if center<state.left or center+40>available:continue
            support=report_support(engine,jid,segments,state,left,right,center,available,d,cancel_event,independent_goal=independent_goal)
            if support is not None:break
        if cancel_event and cancel_event.is_set():return state
        if support is None:
            from .story_watch_exit import APPRAISAL
            cues=[(len(APPRAISAL.findall(norm(t))),left+(b if b-a<=9 else (a+b)/2))
                  for a,b,t in spans if APPRAISAL.search(norm(t))]
            # The long VAD can drop the condensed closing line. A concrete
            # browsing remark may request re-observation; it is never proof.
            for a,b,t in spans:
                if re.search(r'\bvideo[s]? so (?:para|pra) membros?\b',norm(t)):
                    cues.append((0,left+a-17.))
                    break
            eligible=[(weight,center) for weight,center in cues if state.left<=center and center+36<=available]
            if eligible:
                _,center=max(eligible)
                support=watch_support(engine,jid,segments,state,center,available,d,cancel_event)
        if cancel_event and cancel_event.is_set():return state
        if support is None:
            from .story_fade_exit import inspect as inspect_fade, VOICE
            for a,b,text in spans:
                if VOICE.search(norm(text)):
                    center=left+b
                    support=inspect_fade(engine,jid,segments,state,center,available,d,cancel_event)
                    break
        if support is None and state.not_before is not None:
            from .story_showcase import inspect as inspect_showcase,cue as showcase_cue
            for a,b,text in spans:
                if showcase_cue(text) and left+b>=state.not_before:
                    support=inspect_showcase(engine,jid,segments,state,left+b,available,d,cancel_event)
                    if support is not None:break
        opener=None
        from .story_independent_open import inspect as inspect_new_open,opening_cue
        if (checkpoint.name=='single-story.json' or checkpoint.name.startswith('single-auto-')) and not terminal and support is None:
            candidates=[(left+a,left+b,t) for a,b,t in spans if b-a<=14 and opening_cue(t)]
            for cue in candidates[:3]:
                if cancel_event and cancel_event.is_set():break
                opener=inspect_new_open(engine,jid,segments,state,cue,available,d,cancel_event)
                if opener is not None:break
        if cancel_event and cancel_event.is_set():return state
    observed=observe(checkpoint,state,window,spans,available,terminal=terminal,visual=visual,support=support)
    if opener is None or observed.end is not None:return observed
    import hashlib
    from .story_live import register_opening
    next_id=hashlib.sha256(f'single-story-independent:{jid}:{opener.connection}:{opener.at:.3f}'.encode()).hexdigest()[:32]
    register_opening(engine,jid,checkpoint,observed,opener,next_id)
    return observed

def retirement_edge(folder,limit,delivered=frozenset()):
    matched=re.compile(r'single-delivery-([0-9a-f]{32})\.json').fullmatch
    def still_pinned(path):
        m=matched(path.name)
        return not (m and m[1] in delivered)
    files=sorted(p for p in Path(folder).glob('single-*.json') if still_pinned(p))
    if len(files)>128:return 0.
    for p in files:
        try:
            state=load(p)
            limit=min(limit,state.left)
        except FileNotFoundError:continue
        except (OSError,ValueError,TypeError,KeyError):return 0.
    return limit


def delivered_set(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='single_story_delivery'").fetchone():
        return frozenset()
    return frozenset(row[0] for row in db.execute('SELECT clip_id FROM single_story_delivery'))
