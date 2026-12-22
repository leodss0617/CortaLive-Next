"""Strict opening evidence for an independent, continuously captured media item."""
import math,re
from .clip_series import norm
_OPEN=re.compile(r'\b(?:vamos|bora|vou|deixa eu) (?:botar|ver|assistir|abrir|colocar) (?:[\w ]{0,38})\bvideo\b')
_NEG=re.compile(r'\b(?:nao|mesmo|de novo|continuar|novamente|rever)\b')

_INTRO=re.compile(r'\b(?:muito )?bom dia[,;.!]?\s+boa tarde[,;.!]?\s+boa noite\b')

def introduction(line):
    return bool(_INTRO.search(norm(line)))

def announced_video(line):
    text=norm(line)
    m=_OPEN.search(text)
    return bool(m and not _NEG.search(text[max(0,m.start()-10):m.end()+15]))

def opening_cue(line):
    return introduction(line) or announced_video(line)

def appearance(im):
    # Exclude streamer inset and playback chromes; compare coarse independent color of true content.
    import numpy as np
    region=im[25:119,38:173].astype(np.int16)
    red,green,blue=region[:,:,0],region[:,:,1],region[:,:,2]
    g=region.mean(2)
    avg=((red>green+21)&(red>blue+21), (green>red+15)&(green>blue+11),
         (blue>red+17)&(blue>green+9),g>153,g<61,(region.max(2)-region.min(2)>55))
    return tuple(float(z.mean()) for z in avg)

def opening_time(spans,frames):
    if len(spans)>64 or len(frames)>28:return None
    cue=[(a,b) for a,b,t in spans if 0<=a<b and b-a<14 and opening_cue(t)]
    if not cue:return None
    labels=sorted((t,k,s) for t,k,s in frames if math.isfinite(t) and t>=0 and k in ('watch','scene','browse') and
                  len(s)==6 and all(type(v) in (float,int) and 0<=v<=1 for v in s))
    def delta(x,y):return sum(abs(a-b) for a,b in zip(x,y))
    intros=[(a,b) for a,b,text in spans if 0<=a<b and b-a<=12 and introduction(text)]
    for i,(t,k,feat) in enumerate(labels):
        if k!='watch' or not any(a-17<=t<=a+2 for a,b in intros):continue
        prev=[(p,v) for p,z,v in labels[:i] if t-14<=p<t and z!='watch']
        if len(prev)<3 or t-prev[-1][0]>4.2:continue
        if prev[-1][0]-prev[0][0]<6 or any(v[4]<.66 for p,v in prev[-3:]):continue
        post=[(p,z,v) for p,z,v in labels[i:] if t<=p<=t+31]
        if len(post)<9 or post[-1][0]-t<27 or any(y[0]-x[0]>4.2 for x,y in zip(post,post[1:])):continue
        if sum(z=='watch' and p<=t+15 for p,z,v in post)<3:continue
        if not any(z=='scene' and p>=t+20 for p,z,v in post):continue
        if any(z=='browse' or delta(v,prev[-1][1])<.32 for p,z,v in post):continue
        if delta(feat,prev[-1][1])<.72:continue
        return t
    for i,(t,k,feat) in enumerate(labels):
        if k=='browse' or not any(a-1<=t<=b+13 for a,b,line in spans if announced_video(line)):continue
        prev=[(p,v) for p,z,v in labels[:i] if t-16<=p<t and z!='browse']
        post=[(p,z,v) for p,z,v in labels[i:] if t<=p<=t+28]
        if len(prev)<2 or t-prev[-1][0]>4.1 or len(post)<7 or post[-1][0]-t<21:continue
        old=prev[-1][1]
        before_close=sum(delta(v,old)<.58 for p,v in prev)>=2
        if not before_close or delta(feat,old)<.83:continue
        if not any(z=='watch' and p<=t+15 for p,z,v in post):continue
        if not any(z=='scene' and t+12<=p for p,z,v in post):continue
        if any(delta(v,old)<.50 or z=='browse' for p,z,v in post):continue
        if any(b[0]-a[0]>4.2 for a,b in zip(post,post[1:])):continue
        return t
    return None

from dataclasses import dataclass

@dataclass(frozen=True)
class Opening:
    at: float
    connection: str
    score: float

def handoff(path,expected,new,newid):
    """Archive unresolved original; do not create an editorial ending or release raw files."""
    import os
    from pathlib import Path
    from . import story_cursor as c
    path=Path(path)
    with c._lock(path):
        current=c.load(path)
        if current!=expected or current.end is not None or path.name!='single-story.json':
            return current
        if (not re.fullmatch('[0-9a-f]{32}',newid) or newid==current.clip_id or new.connection!=current.connection
                or not math.isfinite(new.at) or not math.isfinite(new.score)
                or new.at-current.left<45 or not 0<=new.score<=100):return current
        old=path.with_name(f'single-parked-auto-{current.clip_id}.json')
        new_archive=path.with_name(f'single-parked-auto-{newid}.json')
        if old.exists() or new_archive.exists():return current
        os.link(path,old,follow_symlinks=False)
        state=c.Cursor(new.at,new.at,new.connection,new.score,newid)
        try:c._write(path,state)
        except BaseException:
            if c.load(path)==current:old.unlink(missing_ok=True)
            raise
        return state

def inspect(engine,jid,segments,state,voice,available,scratch,cancel_event=None):
    """Read closed source around one bounded cue; return an evidenced opening or nothing."""
    import numpy as np, subprocess
    from pathlib import Path
    from . import context_v27
    from .story_single import contiguous
    from .story_watch_exit import label_frame
    start,end=voice[:2]
    if not (0<=start<end<=available) or end-start>14:return None
    intro=introduction(voice[2])
    left=max(state.left,start-24. if intro else end-21.)
    right=min(available,end+37.)
    if right-end<28 or start-left<9:return None
    runs=[]; details=[]; at=0.
    for seg in segments:
        stop=at+float(seg['dur'])
        runs.append((at,stop,seg.get('connection')))
        if stop>left and at<right:details.append((at,stop,seg))
        at=stop
        if at>=right:break
    if not contiguous(runs,left,right):return None
    pocket=context_v27.story_slice(segments,left,right)
    if not pocket:return None
    files,offset,duration=pocket
    parent=(engine.DATA/'sessions'/jid).resolve()
    if any(f.is_symlink() or not f.resolve(strict=True).is_relative_to(parent) for f in files):return None
    names=scratch/'opening-media.txt'
    names.write_text(''.join("file '"+str(f.resolve()).replace("'","'\\''")+"'\n" for f in files))
    try:
        result=subprocess.run(['ffmpeg','-v','error','-nostdin','-threads','1','-f','concat','-safe','0','-i',str(names),
         '-an','-frames:v','24','-vf',f'trim=start={offset:.6f}:duration={duration:.6f},setpts=PTS-STARTPTS,fps=1/3:start_time=0:round=up,scale=240:135',
         '-pix_fmt','rgb24','-threads','1','-f','rawvideo','pipe:1'],capture_output=True,timeout=25)
    except subprocess.TimeoutExpired:return None
    size=240*135*3
    if result.returncode or len(result.stdout)%size or (cancel_event and cancel_event.is_set()):return None
    labels=[]
    for i in range(0,len(result.stdout),size):
        im=np.frombuffer(result.stdout[i:i+size],np.uint8).reshape(135,240,3)
        m=label_frame(im);labels.append((float(i//size*3),m if m in ('watch','browse') else 'scene',appearance(im)))
    t=opening_time(((start-left,end-left,voice[2]),),labels)
    if t is None:return None
    begin=left+t
    if not 45.<begin-state.left or begin>available-20 or not any(a<=begin<b and s.get('connection')==state.connection for a,b,s in details):
        return None
    scores=[]
    for a,b,seg in details:
        z=seg.get('score')
        if a<begin+24 and b>begin and type(z) in (int,float) and math.isfinite(z) and 0<=z<=100:scores.append(float(z))
    if not scores or max(scores)<engine.job_min_score(jid):return None
    return Opening(begin,state.connection,max(scores))
