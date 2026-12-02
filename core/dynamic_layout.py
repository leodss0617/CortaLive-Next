"""Bounded scene-adaptive portrait composition; never synthesize participants."""
from __future__ import annotations
import math, re, time
from dataclasses import dataclass
from pathlib import Path

MODES=('reaction','solo','gameplay','duo','content','side','reaction_large','duo_reaction','gameplay_dominant','alert','group')
PREFERENCES=('auto','single','left','right','full','legacy')+tuple('layout_'+m for m in MODES)
WIDTH,HEIGHT,BAND=720,1280,154
@dataclass(frozen=True)
class Scene:
    start: float
    end: float
    mode: str
    faces: tuple=()
    camera: tuple=()
    tracks: tuple=()

def _inside(face,cam):
    x,y,w,h=face
    a,b,c,d=cam
    return a<=x+w/2<=a+c and b<=y+h/2<=b+d

def choose_mode(faces,camera,inside_motion=0.,outside_motion=0.,speech=False):
    """Visual heuristics, not a claim of semantic recognition."""
    if len(faces)>=3:return 'group'
    if len(faces)==2:
        return 'duo_reaction' if camera and any(_inside(f,camera) for f in faces) and outside_motion>10 else 'duo'
    if camera and faces and _inside(faces[0],camera):
        if outside_motion>25 and outside_motion>inside_motion*2:return 'gameplay_dominant'
        if outside_motion>14 and outside_motion>inside_motion*1.4:return 'gameplay'
        if inside_motion>12 and inside_motion>outside_motion*1.7:return 'reaction_large'
        if speech and outside_motion<5:return 'alert'
        if outside_motion<5 and inside_motion<7:return 'side'
        return 'reaction'
    if faces and faces[0][2]>=.11:return 'solo'
    return 'content'

def safe_mode(mode,faces,camera):
    if mode in ('reaction','gameplay','side','reaction_large','gameplay_dominant','alert') and not camera:return 'solo' if faces and faces[0][2]>=.11 else 'content'
    if mode in ('duo','duo_reaction') and len(faces)<2:return 'reaction' if camera else 'solo' if faces else 'content'
    if mode=='group' and len(faces)<3:return safe_mode('duo',faces,camera)
    if mode=='solo' and not faces:return 'content'
    return mode

def _same(a,b):
    return a[1]==b[1] and (not a[3] and not b[3] or bool(a[3] and b[3]) and max(abs(x-y) for x,y in zip(a[3],b[3]))<.10)

def stable_plan(samples,duration,max_segments=6):
    """Require consecutive observations for changes; avoid flickering cuts."""
    if not samples:return [Scene(0,duration,'content')]
    runs=[]; current=[samples[0]]
    for sample in samples[1:]:
        if _same(sample,current[-1]):current.append(sample)
        else:runs.append(current);current=[sample]
    runs.append(current)
    # Merge isolated samples into the neighboring scene. Geometry comes only
    # from the retained mode's own observations.
    i=0
    while i<len(runs):
        if len(runs[i])==1 and len(runs)>1:
            if i==0:runs.pop(0)
            elif i==len(runs)-1:runs.pop(i)
            else:runs.pop(i)
            i=max(0,i-1)
        else:i+=1
    merged=[]
    for r in runs:
        if merged and _same(merged[-1][-1],r[0]):merged[-1].extend(r)
        else:merged.append(r)
    if len(merged)>max_segments:
        # Avoid dropping the tail: retain a safe full-frame view for it.
        merged=merged[:max_segments-1]+[[(merged[max_segments-1][0][0],'content',(),())]]
    result=[]
    for i,r in enumerate(merged):
        begin=0. if not i else round((merged[i-1][-1][0]+r[0][0])/2*24)/24
        end=duration if i==len(merged)-1 else round((r[-1][0]+merged[i+1][0][0])/2*24)/24
        # Select an actual observed frame with the median face count/position.
        mid=r[len(r)//2];mode,faces,cam=mid[1:]
        tracks=tuple((max(0,min(end-begin,t-begin)),max(fs,key=lambda f:f[2]*f[3])) for t,_,fs,_ in r if fs)
        # An unstable multi-person arrangement is safer shown intact than
        # guessed individual boxes which could crop someone out.
        if mode in ('group','duo','duo_reaction') and any(len(fs)!=len(faces) or any(abs(f[0]-g[0])>.10 or abs(f[1]-g[1])>.10 for f,g in zip(fs,faces)) for _,_,fs,_ in r):
            mode='content';faces=()
        if end>begin:result.append(Scene(begin,end,safe_mode(mode,faces,cam),faces,cam,tracks))
    return result or [Scene(0,duration,'content')]

def analyze(source,start,duration,cameras=(),lines=(),preference='auto',cancel_event=None):
    import cv2
    import numpy as np
    from .camera_single import resolve_haar_cascade
    path=resolve_haar_cascade(cv2)
    if not path:raise RuntimeError('Detector facial indisponível')
    detector=cv2.CascadeClassifier(path)
    cap=cv2.VideoCapture(str(source))
    if not cap.isOpened() or detector.empty():
        cap.release();raise RuntimeError('Detector de cenas indisponível')
    samples=[];previous=None
    count=max(3,min(30,math.ceil(duration/5)+1));deadline=time.monotonic()+65
    candidates=[tuple(map(float,c[3:7])) for c in cameras if c and len(c)>=7]
    try:
        for i in range(count):
            if cancel_event is not None and cancel_event.is_set():raise InterruptedError()
            if time.monotonic()>deadline:raise TimeoutError('Limite de análise de cenas')
            t=min(duration-.05,duration*i/(count-1))
            cap.set(cv2.CAP_PROP_POS_MSEC,(start+max(0,t))*1000)
            ok,frame=cap.read()
            if not ok:continue
            h,w=frame.shape[:2]
            scale=min(1,640/w);small=cv2.resize(frame,(max(2,round(w*scale)),max(2,round(h*scale))),interpolation=cv2.INTER_AREA)
            gray=cv2.cvtColor(small,cv2.COLOR_BGR2GRAY);hh,ww=gray.shape
            raw=detector.detectMultiScale(cv2.equalizeHist(gray),1.12,5,minSize=(24,24))
            faces=[(x/ww,y/hh,bw/ww,bh/hh) for x,y,bw,bh in raw]
            faces.sort(key=lambda f:f[0]+f[2]/2)
            for c in candidates:
                if any(_inside(f,c) for f in faces):continue
                x,y,bw,bh=c;x0,y0=max(0,int(x*ww)),max(0,int(y*hh));x1,y1=min(ww,round((x+bw)*ww)),min(hh,round((y+bh)*hh))
                roi=gray[y0:y1,x0:x1]
                if min(roi.shape,default=0)<12:continue
                rh,rw=roi.shape;ratio=min(3.,320/max(rh,rw));zoom=cv2.resize(roi,(max(1,round(rw*ratio)),max(1,round(rh*ratio))))
                for u,v,fw,fh in detector.detectMultiScale(cv2.equalizeHist(zoom),1.12,5,minSize=(22,22)):
                    faces.append(((x0+u/ratio)/ww,(y0+v/ratio)/hh,fw/ratio/ww,fh/ratio/hh))
            faces.sort(key=lambda f:f[0]+f[2]/2)
            cam=next((c for c in candidates if any(_inside(f,c) for f in faces)),())
            # Prominent faces or faces inside confirmed webcam rectangles only.
            faces=tuple(f for f in faces if f[2]>=.105 or any(_inside(f,c) for c in candidates))
            if w<h*0.76:cam=()
            motion=np.abs(gray.astype('float32')-previous) if previous is not None and previous.shape==gray.shape else np.zeros_like(gray,dtype='float32')
            previous=gray.astype('float32')
            inside=0.;outside=float(motion.mean())
            if cam:
                x,y,bw,bh=cam;x0,y0=max(0,int(x*ww)),max(0,int(y*hh));x1,y1=min(ww,round((x+bw)*ww)),min(hh,round((y+bh)*hh))
                roi=motion[y0:y1,x0:x1]
                if roi.size:
                    inside=float(roi.mean());outside=float((motion.sum()-roi.sum())/max(1,motion.size-roi.size))
            speech=any(float(a)<=t<=float(b) for a,b,*_ in lines)
            mode=choose_mode(faces,cam,inside,outside,speech)
            if i==0 and cam and mode in ('side','alert'):mode='reaction'
            if preference.startswith('layout_'):mode=safe_mode(preference[7:],faces,cam)
            elif preference=='single':mode=safe_mode('solo',faces,cam)
            elif preference=='full':mode='content'
            elif preference in ('left','right'):mode=safe_mode('reaction',faces,cam)
            if h>w*1.32 and preference in ('auto','full'):mode='content'
            samples.append((max(0,t),mode,faces,cam))
    finally:cap.release()
    if len(samples)<2:raise RuntimeError('Amostras de cena insuficientes')
    return stable_plan(samples,duration,max_segments=6 if preference=='auto' else 4)

def _even(x):return max(2,int(x)//2*2)
def _crop(rect,w,h):
    x,y,bw,bh=rect
    x0=max(0,min(w-2,int(x*w)//2*2));y0=max(0,min(h-2,int(y*h)//2*2))
    x1=min(w//2*2,max(x0+2,_even((x+bw)*w)));y1=min(h//2*2,max(y0+2,_even((y+bh)*h)))
    return f'crop={x1-x0}:{y1-y0}:{x0}:{y0}'

def _face_rect(face,w,h,tw,th):
    x,y,bw,bh=face;cx=x+bw/2;cy=y+bh*.82
    # Include head and shoulders, then enlarge as needed for the panel ratio.
    rw=min(1.,max(bw*2.25,bh*2.3*h/w*tw/th))
    rh=min(1.,max(bh*2.3,rw*w/h*th/tw))
    return max(0,min(1-rw,cx-rw/2)),max(0,min(1-rh,cy-rh*.42)),rw,rh

def _fit(w,h):
    return f'scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=fast_bilinear,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=0x101820,setsar=1,format=yuv420p'
def _fill(w,h):
    return f'scale={w}:{h}:force_original_aspect_ratio=increase:force_divisible_by=2:flags=fast_bilinear,crop={w}:{h},setsar=1,format=yuv420p'

def graph(plan,w,h,subtitles=False,brand=True):
    """One encode, contiguous video timeline, original audio mapped separately."""
    g=[];n=len(plan);labels=[f's{i}' for i in range(n)]
    g.append('[0:v]fps=24,setpts=PTS-STARTPTS'+(f',split={n}'+''.join(f'[{x}]' for x in labels) if n>1 else '[s0]'))
    band_y=[]
    for i,s in enumerate(plan):
        p=f'd{i}_';mode=s.mode;src=p+'src';out=p+'out'
        g.append(f'[{labels[i]}]trim=start={s.start:.6f}:end={s.end:.6f},setpts=PTS-STARTPTS[{src}]')
        def split(count):
            names=[p+str(j) for j in range(count)]
            g.append(f'[{src}]split={count}'+''.join(f'[{x}]' for x in names))
            return names
        def panel(input,label,ww,hh,rect=None,fill=False):
            g.append(f'[{input}]'+(_crop(rect,w,h)+',' if rect else '')+(_fill(ww,hh) if fill else _fit(ww,hh))+f'[{label}]')
        def stack(a,b,label,kind='vstack'):
            g.append(f'[{a}][{b}]{kind}=inputs=2[{label}]')
        def footer(label):
            g.append(f'[{label}]pad=720:1280:0:0:color=0x0b1a2b,setsar=1,format=yuv420p[{out}]')
            band_y.append((s.start,s.end,1126))
        if mode in ('reaction','reaction_large') and s.camera:
            a,b=split(2);upper=486 if mode=='reaction' else 720;lower=HEIGHT-BAND-upper
            panel(a,p+'top',720,upper,s.camera,True);panel(b,p+'bottom',720,lower)
            g.append(f'[{p}top]pad=720:{upper+BAND}:0:0:color=0x0b1a2b[{p}topband]')
            stack(p+'topband',p+'bottom',out);band_y.append((s.start,s.end,upper))
        elif mode in ('duo','duo_reaction','group') and len(s.faces)>=2:
            faces=s.faces
            if mode=='group' and len(faces)>4:
                panel(src,p+'main',720,1126);footer(p+'main')
            elif mode=='duo':
                a,b=split(2)
                for j,x in enumerate((a,b)):panel(x,p+'f'+str(j),720,(562,564)[j],_face_rect(faces[j],w,h,720,(562,564)[j]),True)
                stack(p+'f0',p+'f1',p+'main');footer(p+'main')
            elif mode=='duo_reaction':
                a,b,c=split(3)
                for j,x in enumerate((a,b)):panel(x,p+'f'+str(j),360,482,_face_rect(faces[j],w,h,360,482),True)
                stack(p+'f0',p+'f1',p+'top','hstack');panel(c,p+'bottom',720,644);stack(p+'top',p+'bottom',p+'main');footer(p+'main')
            else:
                inputs=split(len(faces))
                for j,x in enumerate(inputs):
                    ww=720 if len(faces)==3 and j==2 else 360
                    hh=562 if j<2 else 564
                    panel(x,p+'f'+str(j),ww,hh,_face_rect(faces[j],w,h,ww,hh),True)
                stack(p+'f0',p+'f1',p+'top','hstack')
                bottom=p+'f2'
                if len(faces)==4:stack(p+'f2',p+'f3',p+'bottom','hstack');bottom=p+'bottom'
                stack(p+'top',bottom,p+'main');footer(p+'main')
        elif mode=='solo' and s.faces:
            rect=_face_rect(max(s.faces,key=lambda f:f[2]*f[3]),w,h,720,1126)
            if s.tracks:
                from .layout_v3 import crop_position_expression
                rw,rh=_even(rect[2]*w),_even(rect[3]*h)
                xs=[];ys=[]
                for t,face in s.tracks:
                    cx=face[0]+face[2]/2;cy=face[1]+face[3]*.82
                    xs.append((t,max(0,min(w-rw,_even(cx*w-rw/2)))))
                    ys.append((t,max(0,min(h-rh,_even(cy*h-rh*.42)))))
                xexpr=crop_position_expression(xs);yexpr=crop_position_expression(ys)
                g.append(f"[{src}]crop={rw}:{rh}:'{xexpr}':'{yexpr}',"+_fill(720,1126)+f"[{p}main]")
            else:panel(src,p+'main',720,1126,rect,True)
            footer(p+'main')
        elif mode in ('side','alert') and s.camera:
            a,b=split(2);cw=270 if mode=='side' else 300;gw=720-cw
            panel(a,p+'game',gw,720);panel(b,p+'cam',cw,720,s.camera,True)
            stack(p+'game',p+'cam',p+'pair','hstack')
            g.append(f'[{p}pair]pad=720:1126:0:{203 if mode=="side" else 80}:color=0x101820[{p}main]')
            footer(p+'main')
        else:
            # Preserve the entire original scene/HUD, even in gameplay modes.
            a,b,*extra=split(3 if mode in ('gameplay','gameplay_dominant') and s.camera else 2)
            g.append(f'[{a}]scale=180:320:flags=fast_bilinear,boxblur=12:2,scale=720:1126:flags=fast_bilinear,setsar=1,format=yuv420p[{p}bg]')
            gh=406 if mode=='gameplay' else 540 if mode=='gameplay_dominant' else 1126
            if extra:
                panel(b,p+'game',720,gh)
                gy=500 if mode=='gameplay' else 300
                g.append(f'[{p}bg][{p}game]overlay=0:{gy}:format=yuv420[{p}base]')
                cw,ch=(360,254) if mode=='gameplay' else (232,164)
                panel(extra[0],p+'cam',cw,ch,s.camera,True)
                g.append(f'[{p}base][{p}cam]overlay={(720-cw)//2 if mode=="gameplay" else 24}:{170 if mode=="gameplay" else 80}:format=yuv420[{p}main]')
            else:
                # Full source over blurred surround, no opaque padding.
                g.append(f'[{b}]scale=720:1126:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=fast_bilinear,setsar=1[{p}game]')
                g.append(f'[{p}bg][{p}game]overlay=(W-w)/2:(H-h)/2:format=yuv420[{p}main]')
            footer(p+'main')
    outputs=''.join(f'[d{i}_out]' for i in range(n))
    g.append(outputs+(f'concat=n={n}:v=1:a=0[pre]' if n>1 else 'null[pre]'))
    label='pre'
    if brand:
        expr=str(band_y[-1][2])
        for _,end,y in reversed(band_y[:-1]):expr=f'if(lt(t,{end:.6f}),{y},{expr})'
        g.append('movie=dynamic-brand.png,format=rgba[brand]')
        g.append(f'[{label}][brand]overlay=0:\'{expr}\':format=auto:eof_action=repeat[marked]')
        g.append('[marked]ass=dynamic-labels.ass[branded]');label='branded'
    g.append(f'[{label}]'+('ass=subtitles.ass[out]' if subtitles else 'null[out]'))
    return ';'.join(g)

def make_brand(assets,scratch,plan,name,title):
    """Reuse exact channel logo and existing platform icons; add YouTube play mark."""
    import cv2,numpy as np
    assets=Path(assets);scratch=Path(scratch)
    canvas=np.full((154,720,3),(43,26,11),dtype=np.uint8)
    def add(path,x,y,ww,hh):
        img=cv2.imread(str(path),cv2.IMREAD_UNCHANGED)
        if img is None:raise FileNotFoundError(path)
        ratio=min(ww/img.shape[1],hh/img.shape[0]);img=cv2.resize(img,(max(1,round(img.shape[1]*ratio)),max(1,round(img.shape[0]*ratio))),interpolation=cv2.INTER_AREA)
        iy=y+(hh-img.shape[0])//2;ix=x+(ww-img.shape[1])//2
        region=canvas[iy:iy+img.shape[0],ix:ix+img.shape[1]]
        if img.ndim==3 and img.shape[2]==4:
            alpha=img[:,:,3:4].astype(float)/255;region[:]=(region*(1-alpha)+img[:,:,:3]*alpha).astype(np.uint8)
        else:region[:]=img[:,:,:3]
    add(assets/'clipesdss_logo.png',590,20,110,110)
    for fn,x,y in [('Kick.com_icon_logo.png',20,27),('Twitch_icon_2012.png',91,27),('Tiktok_icon.png',20,88)]:
        add(assets/'platform'/fn,x,y,46,42)
    # YouTube's recognizable red play-button symbol, no wordmark.
    cv2.rectangle(canvas,(91,94),(137,125),(0,0,255),-1)
    cv2.ellipse(canvas,(91,109),(7,15),0,90,270,(0,0,255),-1);cv2.ellipse(canvas,(137,109),(7,15),0,-90,90,(0,0,255),-1)
    cv2.fillConvexPoly(canvas,np.array([[109,99],[109,120],[125,109]],dtype=np.int32),(255,255,255))
    if not cv2.imwrite(str(scratch/'dynamic-brand.png'),canvas):raise OSError('Marca não gravada')
    def clean(s,n):return re.sub(r'[\\{}\r\n]+',' ',str(s or '')).strip()[:n]
    name=clean(name,36) or 'Canal não identificado'
    title=clean(title,62)
    def stamp(t):return f'{int(t//3600)}:{int(t//60)%60:02d}:{t%60:05.2f}'
    ass='''[Script Info]
ScriptType: v4.00+
PlayResX: 720
PlayResY: 1280
WrapStyle: 2
[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Name,DejaVu Sans,26,&H00FFFFFF,&H00FFFFFF,&H00101010,&H00000000,-1,0,0,0,100,100,0,0,1,1,0,5,0,0,0,1
Style: Title,DejaVu Sans,20,&H00FFFFFF,&H00FFFFFF,&H00101010,&H00000000,0,0,0,0,100,100,0,0,1,1,0,5,0,0,0,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
'''
    import textwrap
    title=r'\N'.join(textwrap.wrap(title,28)[:3])
    for s in plan:
        y=486 if s.mode=='reaction' and s.camera else 720 if s.mode=='reaction_large' and s.camera else 1126
        # Exact position varies with scene; avoid a competing banner.
        for style,txt,dy in [('Name',name,43),('Title',title,101)]:
            if txt:ass+=f'Dialogue: 0,{stamp(s.start)},{stamp(s.end)},'+style+',,0,0,0,,{\\pos(369,'+str(y+dy)+')}'+txt+'\n'
    (scratch/'dynamic-labels.ass').write_text(ass,encoding='utf-8')
