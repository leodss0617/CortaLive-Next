"""Explicit showcase completion plus a separate observed subject and view.
Only for narrowly deferred candidates; silence, score or a camera cut alone cannot close it.
"""
import math,re
from .clip_series import norm,words
CLOSE=re.compile(r'\b(?:nao (?:tem|tenho|ha)(?: mais)? nada (?:mais )?(?:para|pra) mostrar|(?:tem|tenho)(?: mais)? nada (?:mais )?(?:para|pra) mostrar nao|ja mostrei tudo|ja apresentei tudo|terminei de mostrar|terminamos de mostrar)\b')
UPCOMING=re.compile(r'\b(?:mas|porem|falta|ainda vou|ainda tem|vou continuar|vou mostrar mais)\b')
MOVE=re.compile(r'\b(?:vou|vamos|bora|deixa eu)\s+(?:mostrar|apresentar|ver|olhar|conferir|ir|abrir|falar)\b')
NOISE={'mostrar','mais','nada','acho','banheiro','paradas','paradinhas','paradinha','ligado','agora','beleza','aqui','importar','falar','entao','galera','senhores','quando','tipo'}

def cue(t):return isinstance(t,str) and '?' not in t and bool(CLOSE.search(norm(t))) and not UPCOMING.search(norm(t))
def _rows(spans):
    return sorted((float(a),float(b),norm(t).strip()) for a,b,t in spans if isinstance(t,str) and isinstance(a,(float,int)) and isinstance(b,(float,int)) and math.isfinite(a) and math.isfinite(b) and 0<=a<b)
def proposed(spans):
    rows=_rows(spans)
    close=[(a,b,t) for a,b,t in rows if cue(t)]
    for i,(a,b,t) in enumerate(close):
        # ASR may merge two real repeated closing phrases into one span.
        # Two literal repeats remain required; distinct new topic and visual
        # evidence independently corroborate them.
        pair=(a,b,t) if len(CLOSE.findall(t))>=2 and b-a>=3 else next((q for q in close[i+1:] if 1<=q[0]-a<=12 and q[1]-b>=1),None)
        if not pair:continue
        for j,(x,y,text) in enumerate(rows):
            if not 6<=x-pair[1]<=38 or not MOVE.search(text):continue
            prior=[v for u,z,v in rows if x-32<=z<=x and not cue(v)]
            after=[v for u,z,v in rows[j+1:] if y-.25<=u<=x+30 and z<=x+36]
            if len(prior)<2 or len(after)<2:continue
            old=set().union(*(words(v)-NOISE for v in prior))
            new=set().union(*(words(v)-NOISE for v in [text]+after))
            if not old or len(new)<4 or len(new&old)/len(new)>.17:continue
            # Do not close if the new statement carries a repeated specific old topic.
            repeated={w for w in old if sum(w in words(v) for v in prior)>=2}
            # A single repeated generic metaphor can cross subjects. Reject
            # multiple persistent old tokens, or a substantial common topic.
            if len(repeated&new)>=2:continue
            return x
    return None

def visual_witness(frames,handoff):
    import cv2,numpy as np
    def hist(im):
        h,w=im.shape[:2]
        a=im[round(h*.13):round(h*.81),round(w*.245):round(w*.97)]
        if a.size==0:return None
        bins=cv2.calcHist([cv2.cvtColor(a,cv2.COLOR_BGR2HSV)],[0,1,2],None,[12,8,8],[0,180,0,256,0,256])
        return cv2.normalize(bins,None,alpha=1,norm_type=cv2.NORM_L1).ravel()
    before=[(t,hist(f)) for t,f in frames if handoff-32<=t<=handoff-7]
    after=[(t,hist(f)) for t,f in frames if handoff+5<=t<=handoff+28]
    before=[(t,h) for t,h in before if h is not None];after=[(t,h) for t,h in after if h is not None]
    if len(before)<3 or before[-1][0]-before[0][0]<8 or len(after)<2:return ()
    def dist(a,b):return cv2.compareHist(a,b,cv2.HISTCMP_BHATTACHARYYA)
    within=float(np.median([dist(a,b) for i,(_,a) in enumerate(before) for _,b in before[i+1:]]))
    if within>.47:return ()
    new=[(t,'showcase_new') for t,h in after if float(np.median([dist(h,q) for _,q in before]))>=max(.38,within+.065)]
    if len(new)<2 or new[-1][0]-new[0][0]<7:return ()
    return tuple((t,'showcase_old') for t,h in before)+tuple(new)

def showcase_exit(spans,visual):
    t=proposed(spans)
    if t is None:return None
    old=sorted(x for x,k in visual if k=='showcase_old' and t-32<=x<=t-7)
    new=sorted(x for x,k in visual if k=='showcase_new' and t+5<=x<=t+28)
    if len(set(old))<3 or len(set(new))<2 or old[-1]-old[0]<8 or new[-1]-new[0]<7:return None
    return t

def inspect(engine,jid,segments,state,center,available,scratch,cancel_event=None):
    from . import context_v27
    from .story_single import contiguous,Probe
    from pathlib import Path
    import subprocess,wave,numpy as np
    left=max(state.left,center-15.);right=min(available,center+65.)
    if right-center<57:return None
    blocks=[];at=0.
    for seg in segments:
        end=at+float(seg['dur']);blocks.append((at,end,seg.get('connection'),seg['path']));at=end
        if at>=right:break
    if not contiguous([(a,b,k) for a,b,k,_ in blocks],left,right):return None
    item=context_v27.story_slice(segments,left,right)
    if not item:return None
    files,offset,duration=item;folder=(engine.DATA/'sessions'/jid).resolve()
    if any(p.is_symlink() or not p.resolve(strict=True).is_relative_to(folder) for p in files):return None
    p=scratch/'showcase.txt';p.write_text(''.join("file '"+str(f.resolve()).replace("'","'\\''")+"'\n" for f in files))
    wav=scratch/'showcase.wav'
    try:
        r=subprocess.run(['ffmpeg','-v','error','-nostdin','-threads','1','-f','concat','-safe','0','-i',str(p),'-ss',str(offset),'-t',str(duration),'-vn','-ac','1','-ar','16000',str(wav)],capture_output=True,timeout=30)
    except subprocess.TimeoutExpired:return None
    if r.returncode:return None
    with wave.open(str(wav),'rb') as w:
        if (w.getnchannels(),w.getframerate(),w.getsampwidth())!=(1,16000,2) or abs(w.getnframes()/16000-duration)>.2:return None
    rows=tuple(x[:3] for x in engine.transcribe(wav,jid=jid,cancel_event=cancel_event))
    if engine.TRANSCRIPTION_LAST_ERROR or (cancel_event and cancel_event.is_set()):return None
    t=proposed(rows)
    if t is None:return None
    if not 0<=t<=duration-12:return None
    frames=[]
    for q in [-29,-23,-17,-13,-9,7,12,18,25]:
        u=t+q
        if not 0<=u<duration:continue
        point=left+u
        match=next(((a,p) for a,b,k,p in blocks if a<=point<b),None)
        if not match:continue
        a,p=match
        if cancel_event and cancel_event.is_set():return None
        try:r=subprocess.run(['ffmpeg','-v','error','-nostdin','-ss',str(point-a),'-threads','1','-i',p,'-frames:v','1','-an','-vf','scale=320:180','-pix_fmt','bgr24','-f','rawvideo','pipe:1'],capture_output=True,timeout=5)
        except subprocess.TimeoutExpired:continue
        if r.returncode or len(r.stdout)!=320*180*3:continue
        frames.append((u,np.frombuffer(r.stdout,np.uint8).reshape(180,320,3)))
    visual=visual_witness(frames,t);end=showcase_exit(rows,visual)
    if end is None:return None
    return Probe(left,right,rows,visual)
