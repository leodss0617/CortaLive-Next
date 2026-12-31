"""Bounded scene-adaptive portrait composition; never synthesize participants."""
from __future__ import annotations
import math, re, time, wave, json, sqlite3, os, subprocess
from dataclasses import dataclass
from pathlib import Path

MODES=('reaction','solo','group','reaction_large','content')
# Old saved choices are migrated at read time; never render an obsolete layout.
ALIASES={'single':'solo','full':'content','left':'reaction','right':'reaction','legacy':'auto',
 'layout_gameplay':'reaction','layout_duo':'group','layout_side':'reaction',
 'layout_duo_reaction':'group','layout_gameplay_dominant':'content','layout_alert':'reaction_large'}
PREFERENCES=('auto','layout_full_safe')+tuple('layout_'+m for m in MODES)+tuple(ALIASES)
WIDTH,HEIGHT,BAND=720,1280,96
def normalize_preference(value):
    v=ALIASES.get(value,value)
    if v in ('auto','layout_full_safe'):return v
    if v.startswith('layout_') and v[7:] in MODES:return v
    if v in MODES:return 'layout_'+v
    return 'auto'
@dataclass(frozen=True)
class Scene:
    start: float
    end: float
    mode: str
    faces: tuple=()
    camera: tuple=()
    tracks: tuple=()
    focus: tuple=()
    effect: str="none"
    detail: tuple=()
    preserve: bool=False
    main_first: bool=False
    main_crop: tuple=()
    native_camera: bool=False
    content_panels: tuple=()

def validate_context(raw,duration):
    """Untrusted AI advice: bounded, nonoverlapping intervals; no executable text."""
    if not isinstance(raw,list) or not 1<=len(raw)<=8:return []
    result=[];last=0.
    for item in raw:
        if not isinstance(item,dict):return []
        a,b,c=(item.get(k) for k in ('start','end','confidence'))
        if any(type(v) not in (int,float) or not math.isfinite(v) for v in (a,b,c)):return []
        if not 0<=a<b<=duration+.25 or a<last-.05 or not 0<=c<=1:return []
        mode=item.get('mode');reason=item.get('reason');cam=item.get('camera',[])
        if mode not in MODES or not isinstance(reason,str) or not reason.strip() or len(reason)>500:return []
        if not isinstance(cam,list) or len(cam) not in (0,4):return []
        if cam:
            if any(type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=1 for v in cam):return []
            x,y,w,h=cam
            if w<.08 or h<.08 or x+w>1.001 or y+h>1.001 or w*h>.7:cam=[]
        last=b
        if c>=.85 and b-a>=3.5:
            item_out=dict(start=float(a),end=min(float(b),duration),mode=mode,confidence=float(c),reason=reason[:500],camera=cam)
            effect=item.get('effect','none');detail=item.get('detail',[])
            if isinstance(effect,str) and effect in ('closeup','monochrome','object') and c>=.94:
                if effect!='object':item_out['effect']=effect
                elif isinstance(detail,list) and len(detail)==4 and all(type(v) in (int,float) and math.isfinite(v) for v in detail):
                    x,y,w,h=detail
                    if 0<=x<=1 and 0<=y<=1 and .10<=w<=.65 and .12<=h<=.90 and x+w<=1 and y+h<=1:
                        item_out.update(effect=effect,detail=detail)
            result.append(item_out)
    return result

def read_source_context(home,clip_id,files,offset,duration,full=False):
    """Read only the current event for the same immutable original source window."""
    if not clip_id:return 'UNAVAILABLE',[]
    try:
        from publisher_local.hybrid_client import load_config
        cfg=load_config(home)
        if cfg.get('enabled') is not True or cfg.get('media_consent') is not True:return 'UNAVAILABLE',[]
        if (Path(home)/'context.stop').exists():return 'UNAVAILABLE',[]
        dbpath=Path(home)/'queue.sqlite3'
        if not dbpath.is_file():return 'MISSING',[]
        db=sqlite3.connect(dbpath.resolve().as_uri()+'?mode=ro',uri=True,timeout=1)
        db.row_factory=sqlite3.Row
        try:
            row=db.execute("""SELECT e.* FROM hybrid_current c JOIN hybrid_events e ON c.event_id=e.event_id
                WHERE c.clip_id=? AND e.action='ANALYZE' AND NOT EXISTS
                (SELECT 1 FROM hybrid_tombstones t WHERE t.clip_id=c.clip_id)""",(clip_id,)).fetchone()
        finally:db.close()
        if not row:return 'MISSING',[]
        if row['state'] not in ('PENDING','RETRY','IN_FLIGHT','SENT','DONE'):return 'UNAVAILABLE',[]
        if json.loads(row['payload_json']).get('layout_source_version')!=1:return 'UNAVAILABLE',[]
        manifest=json.loads(row['source_manifest_json'] or '{}')
        if abs(float(manifest.get('offset',-1))-offset)>.05 or abs(float(manifest.get('duration',-1))-duration)>.25:return 'UNAVAILABLE',[]
        expected=manifest.get('files',[])
        if len(expected)!=len(files):return 'UNAVAILABLE',[]
        for raw,item in zip(files,expected):
            p=Path(raw);stat=p.stat()
            if p.resolve()!=Path(item['path']).resolve() or stat.st_size!=item['size'] or stat.st_mtime_ns!=item['mtime_ns']:return 'UNAVAILABLE',[]
        result=json.loads(row['result_json'] or '{}')
        if full:
            analysis=result.get('_remote_completed',result if row['state']=='DONE' else None)
            if isinstance(analysis,dict) and 'cut_incomplete' in analysis:return 'READY',analysis
            if row['state']=='DONE' or time.time()-row['created']>180:return 'UNAVAILABLE',[]
            return 'WAITING',[]
        plan=validate_context(result.get('layout_scenes'),duration)
        if plan:return 'READY',plan
        if row['state']=='DONE' or time.time()-row['created']>180:return 'UNAVAILABLE',[]
        return 'WAITING',[]
    except (OSError,ValueError,TypeError,KeyError,sqlite3.Error):return 'UNAVAILABLE',[]

def contextual_mode(local,faces,cam,advice):
    if not advice:return local,cam
    mode=advice['mode']
    people=[f for f in faces if cam and _inside(f,cam)]
    # Gemini supplies meaning; local evidence controls actual cropping.
    if mode=='group':
        if len(people)>=2 and max(f[0]+f[2]/2 for f in people)-min(f[0]+f[2]/2 for f in people)>cam[2]*.25:return 'group',cam
        if cam:return 'reaction',cam
        return ('group' if len(faces)>=2 else 'content'),()
    if mode=='solo':
        if len(people)==1 and advice['confidence']>=.93 and advice.get('camera') and same_camera(cam,advice['camera']):return 'solo',cam
        if cam:return local,cam
        if not cam and len(faces)==1 and faces[0][2]>=.18:return 'solo',()
        return local,cam
    if mode=='reaction_large' and len(people)==1 and advice['confidence']>=.90:return mode,cam
    if mode=='content' and advice['confidence']>=.90:return 'content',cam
    if mode=='reaction' and cam:return 'reaction',cam
    return local,cam

def _inside(face,cam):
    x,y,w,h=face
    a,b,c,d=cam
    return a<=x+w/2<=a+c and b<=y+h/2<=b+d

def frame_webcam_visible(gray,camera,hint):
    if not camera:return False
    return _edge_present(gray,camera) or bool(
        hint and hint['mode'] in ('reaction','reaction_large','group','content')
        and hint['confidence']>=.90 and hint.get('camera') and same_camera(camera,hint['camera'])
    )


def inset_signature(gray,camera):
    """Coarse spatial texture inside an independently verified webcam."""
    import cv2
    if not camera:return None
    h,w=gray.shape
    x,y,cw,ch=camera
    top,bottom=max(0,round(y*h)+2),min(h,round((y+ch)*h)-2)
    left,right=max(0,round(x*w)+2),min(w,round((x+cw)*w)-2)
    if bottom-top<24 or right-left<36:return None
    tiny=cv2.resize(gray[top:bottom,left:right],(48,36),interpolation=cv2.INTER_AREA)
    return tiny.reshape(3,12,4,12).transpose(0,2,1,3).reshape(12,144).astype('float32')


def same_inset_pixels(current,references):
    """Keep the same room across game cuts, not a similarly shaped HUD."""
    import numpy as np
    if current is None:return False
    centered=current-current.mean(axis=1,keepdims=True)
    cs=current.std(axis=1)
    votes=np.zeros(12,dtype='int32')
    for ref in references:
        if ref is None:continue
        rs=ref.std(axis=1)
        contrast=np.abs(current-ref).mean(axis=1)
        correlation=(centered*(ref-ref.mean(axis=1,keepdims=True))).mean(axis=1)/np.maximum(cs*rs,1)
        matched=(cs>=9)&(rs>=9)&(contrast<=23)&(correlation>=.71)
        if int(matched.sum())>=6:return True
        votes+=matched
    # When the streamer turns, a few coherent room features can remain
    # visible. Require agreement against two anchors in all vertical thirds.
    anchored=(votes>=2).reshape(3,4)
    return int(anchored.sum())>=4 and bool(anchored.any(axis=1).all())


def isolated_verified_inset(gray,camera):
    """A loading/black game is not evidence that the known webcam vanished."""
    import numpy as np
    if not camera:return False
    h,w=gray.shape;x,y,cw,ch=camera
    x0,x1=round(x*w),round((x+cw)*w)
    y0,y1=round(y*h),round((y+ch)*h)
    roi=gray[y0:y1,x0:x1]
    if roi.size<900 or float(roi.std())<19:return False
    bright=int(np.count_nonzero(roi>42))
    outside=int(np.count_nonzero(gray>24))-int(np.count_nonzero(roi>24))
    return bright>=roi.size*.33 and outside<=(gray.size-roi.size)*.055 and _edge_present(gray,camera)


def prominent_full_frame_faces(faces,camera):
    # A cut to a larger, central presenter must not be overridden by a
    # smaller portrait inside the coordinates of the previous scene's inset.
    return tuple(f for f in faces if f[2]>=.14 and f[3]>=.23
                 and .18<=f[0]+f[2]/2<=.82 and (not camera or not _inside(f,camera)))


def choose_mode(faces,camera,inside_motion=0.,outside_motion=0.,speech=False,impact=False):
    # A confirmed camera with content always outranks incidental game faces.
    if camera:
        people=tuple(f for f in faces if _inside(f,camera))
        if len(people)>=2 and max(f[0]+f[2]/2 for f in people)-min(f[0]+f[2]/2 for f in people)>camera[2]*.25:return 'group'
        if impact and people and inside_motion>18 and inside_motion>outside_motion*1.8:return 'reaction_large'
        return 'reaction'
    prominent=tuple(f for f in faces if f[2]>=.075 and f[3]>=.10)
    if len(prominent)>=2:return 'group'
    if len(prominent)==1:return 'solo'
    return 'content'

def safe_mode(mode,faces,camera):
    if mode in ('reaction','reaction_large') and not camera:
        return 'solo' if len(faces)==1 and faces[0][2]>=.22 else 'content'
    if mode=='group' and (len(tuple(f for f in faces if _inside(f,camera)))<2 if camera else len(faces)<2):return 'reaction' if camera else 'content'
    if mode=='solo' and not faces:return 'reaction' if camera else 'content'
    return mode

def _same(a,b):
    return a[1]==b[1] and (not a[3] and not b[3] or bool(a[3] and b[3]) and max(abs(x-y) for x,y in zip(a[3],b[3]))<.10)

def layout_boundary_refiner(source,start,*,cancel_event=None):
    """Locate a hard cut inside an already confirmed layout-change window."""
    import numpy as np
    fps,w,h=12,64,36
    budget=time.monotonic()+7.0
    remaining=12
    def find(left,right,_coarse):
        nonlocal remaining
        span=right-left
        if remaining<=0 or not .24<=span<=5.0:return None
        if cancel_event is not None and cancel_event.is_set():raise InterruptedError()
        now=time.monotonic()
        if now>=budget:return None
        remaining-=1
        argv=['ffmpeg','-v','error','-nostdin','-threads','1','-filter_threads','1',
              '-ss',f'{max(0.,start+left):.6f}','-i',str(source),'-an','-sn','-dn',
              '-t',f'{span+.02:.6f}','-vf',f'fps={fps},scale={w}:{h}:flags=area,format=rgb24',
              '-c:v','rawvideo','-threads','1','-f','rawvideo','pipe:1']
        try:r=subprocess.run(argv,capture_output=True,timeout=min(2.,max(.10,budget-now)))
        except (OSError,subprocess.TimeoutExpired):return None
        if r.returncode or len(r.stdout)%(w*h*3):return None
        frames=np.frombuffer(r.stdout,np.uint8).reshape(-1,w*h*3).astype(np.int16)
        if len(frames)<4:return None
        motion=np.abs(np.diff(frames,axis=0)).mean(axis=1)
        i=int(motion.argmax());peak=float(motion[i]);local=float(np.median(motion))
        runner=max((float(x) for j,x in enumerate(motion) if abs(i-j)>1),default=0.)
        # Reject pans and flashes with competing jumps; keep crop stable.
        if peak<27 or peak<1.7*local+8 or peak<1.28*runner:return None
        at=left+(i+1)/fps
        return at if left<at<right else None
    return find


def stable_plan(samples,duration,max_segments=None,scene_cuts=(),*,refine_boundary=None):
    # Require repeated observations. An isolated miss in an otherwise
    # confirmed webcam is not a scene change.
    if not samples:return [Scene(0,duration,'content')]
    runs=[]
    for sample in samples:
        if runs and _same(sample,runs[-1][-1]):runs[-1].append(sample)
        else:runs.append([sample])
    def reliable_run(run):
        if len(run)<2:return False
        span=run[-1][0]-run[0][0]
        if span>=3.5:return True
        # The evenly spaced sampler can yield ~3.488s for a nominal 3.5s
        # interval. Give only repeated, large full-source faces a two-frame
        # tolerance; avoid rewarding an inset miss, tiny face or brief flash.
        def strong_full_source(sample):
            _,mode,faces,camera=sample
            return mode=='solo' and not camera and any(
                f[2]>=.24 and f[3]>=.50 and .20<=f[0]+f[2]/2<=.80 for f in faces)
        return span>=3.5-2/24 and strong_full_source(run[0]) and strong_full_source(run[-1])
    reliable=[r for r in runs if reliable_run(r)]
    if not reliable:
        camera_runs=[r for r in runs if r[0][3]]
        reliable=[max(camera_runs or runs,key=len)] if any(len(r)>=2 for r in runs) else [[(0,'content',(),())]]
    merged=[]
    for r in reliable:
        if merged and _same(merged[-1][-1],r[0]):merged[-1].extend(r)
        else:merged.append(r)
    # If the limit is reached, retain the last validated layout, not a blurred fallback.
    if max_segments is not None and len(merged)>max_segments:
        merged=merged[:max_segments]
    # Scene changes can align a confirmed layout switch, never create one or end a clip.
    def boundary(left,right):
        midpoint=(left+right)/2
        cuts=[cut for cut in scene_cuts if left<cut<right]
        coarse=min(cuts,key=lambda cut:abs(cut-midpoint)) if cuts else None
        if refine_boundary is None:at=midpoint if coarse is None else coarse
        else:
            exact=refine_boundary(left,right,coarse)
            # Gradual changes have no hard cut to snap to. Do not move the
            # new crop earlier than its first validated sample.
            at=right if exact is None else exact
        return round(at*24)/24
    # Resolve each transition once; adjacent segments must share its timestamp.
    boundaries=[0.]+[boundary(a[-1][0],b[0][0]) for a,b in zip(merged,merged[1:])]+[duration]
    result=[]
    for i,r in enumerate(merged):
        begin,end=boundaries[i:i+2]
        mid=r[len(r)//2];mode,faces,cam=mid[1:]
        tracks=[]
        previous=None
        for t,_,fs,c in r:
            people=[f for f in fs if not cam or _inside(f,cam)]
            if not people:continue
            f=max(people,key=lambda f:f[2]*f[3]/(1+6*abs(f[0]+f[2]/2-previous)) if previous is not None else f[2]*f[3])
            previous=f[0]+f[2]/2
            tracks.append((max(0,min(end-begin,t-begin)),f))
        tracks=tuple(tracks)
        if end>begin:result.append(Scene(begin,end,safe_mode(mode,faces,cam),faces,cam,tracks))
    return result or [Scene(0,duration,'content')]

def _edge_present(gray,cam):
    # Verify the existing rectangle boundary, not the current facial expression.
    import numpy as np
    h,w=gray.shape;x,y,bw,bh=cam
    x0,y0=int(x*w),int(y*h);x1,y1=int((x+bw)*w),int((y+bh)*h)
    if x1-x0<18 or y1-y0<18:return False
    a=gray.astype('float32')
    strengths=[]
    for xx in (x0,x1):
        if 5<xx<w-5:
            strengths.append(max(float(np.abs(a[y0+3:y1-3,k+1]-a[y0+3:y1-3,k]).mean()) for k in range(xx-4,xx+4)))
    for yy in (y0,y1):
        if 5<yy<h-5:
            strengths.append(max(float(np.abs(a[k+1,x0+3:x1-3]-a[k,x0+3:x1-3]).mean()) for k in range(yy-4,yy+4)))
    return len([v for v in strengths if v>=12])>=2

def audio_impacts(path):
    # Relative loudness in the clip, not an absolute volume or inferred emotion.
    import numpy as np
    if not path:return set()
    try:
        with wave.open(str(path),'rb') as wav:
            if wav.getsampwidth()!=2:return set()
            rate=wav.getframerate();channels=wav.getnchannels()
            values=[]
            while True:
                data=wav.readframes(rate*2)
                if not data:break
                a=np.frombuffer(data,dtype='<i2').astype('float32')/32768
                values.append(float(np.sqrt(np.mean(a*a))))
        if len(values)<4:return set()
        baseline=max(.02,float(np.median(values)))
        return {i for i,v in enumerate(values) if v>=max(.09,baseline*2.3)}
    except (OSError,wave.Error,ValueError,EOFError):return set()

def corner_webcam(source,start,duration,cancel_event=None):
    """Recover a real corner inset using recurring faces AND localized borders.

    Search the entire corner at enlarged resolution: small faces that fail
    the full-frame detector must not force a letterboxed export.
    """
    import cv2,numpy as np
    from .camera_single import resolve_haar_cascade
    path=resolve_haar_cascade(cv2)
    if not path:return ()
    detector=cv2.CascadeClassifier(path);profile=profile_detector(cv2,path)
    cap=cv2.VideoCapture(str(source));frames=[];deadline=time.monotonic()+32
    try:
        for fraction in (.04,.19,.35,.51,.68,.84,.95):
            if cancel_event is not None and cancel_event.is_set():raise InterruptedError()
            if time.monotonic()>deadline:break
            cap.set(cv2.CAP_PROP_POS_MSEC,(start+duration*fraction)*1000)
            ok,frame=cap.read()
            if not ok:continue
            if frame.shape[1]<frame.shape[0]:return ()
            frame=cv2.resize(frame,(720,406),interpolation=cv2.INTER_AREA)
            frames.append(cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY))
    finally:cap.release()
    if len(frames)<3:return ()
    best=None
    for flipx,flipy in ((False,False),(True,False),(False,True),(True,True)):
        normalized=[f[::-1 if flipy else 1,::-1 if flipx else 1] for f in frames]
        hits=[]
        for gray in normalized:
            roi=gray[:162,:280]
            upright=roi[::-1] if flipy else roi
            zoom=cv2.resize(upright,None,fx=2,fy=2)
            boxes=detector.detectMultiScale(cv2.equalizeHist(zoom),1.1,4,minSize=(26,26),maxSize=(150,150))
            if flipy:boxes=[(x,324-y-h,w,h) for x,y,w,h in boxes]
            eligible=[(x/2,y/2,w/2,h/2) for x,y,w,h in boxes if 12<=w/2<=75 and 14<=x/2+w/4<=235 and 14<=y/2+h/4<=135]
            hits.append(eligible)
        all_faces=[f for group in hits for f in group]
        processed=[]
        for anchor in all_faces:
            ax,ay,aw,ah=anchor;cx=ax+aw/2;cy=ay+ah/2
            matches=[min((f for f in group if abs(f[0]+f[2]/2-cx)<28 and abs(f[1]+f[3]/2-cy)<30 and .55< f[2]/aw<1.8),key=lambda f:abs(f[0]+f[2]/2-cx)+abs(f[1]+f[3]/2-cy),default=None) for group in hits]
            found=[f for f in matches if f is not None]
            if len(found)<max(3,math.ceil(len(frames)*.55)):continue
            if any(abs(cx-u)<20 and abs(cy-v)<20 for u,v in processed):continue
            processed.append((cx,cy))
            x,y,fw,fh=np.median(found,axis=0);cx=x+fw/2;cy=y+fh/2
            a=np.stack(normalized).astype('float32')
            dx=np.median(np.abs(a[:,:,1:]-a[:,:,:-1]),axis=0)
            dy=np.median(np.abs(a[:,1:,:]-a[:,:-1,:]),axis=0)
            # Search a rectangle enclosing the face, with actual right/bottom borders.
            lefts=[0]+list(range(2,min(36,max(3,int(x-5))),2))
            tops=[0]+list(range(2,min(40,max(3,int(y-5))),2))
            # Prefer real outer borders over internal furniture seams.
            left=max(lefts,key=lambda l: float(dx[max(0,int(y-12)):min(406,int(y+fh*2)),l-1].mean()) if l else 8)
            top=max(tops,key=lambda z: float(dy[z-1,max(0,int(x-15)):min(720,int(x+fw+15))].mean()) if z else 8)
            right_min=max(int(x+fw+8),int(left+fw*2.2),70);right_max=min(278,int(left+fw*9))
            bottom_min=max(int(y+fh+8),int(top+fh*1.8),45);bottom_max=min(168,int(top+fh*6))
            for right in range(right_min,right_max+1,2):
                for bottom in range(bottom_min,bottom_max+1,2):
                    rw=right-left;rh=bottom-top
                    if not 1.25<=rw/rh<=2.35:continue
                    if not .2<=(cx-left)/rw<=.8 or not .15<=(cy-top)/rh<=.78:continue
                    v=max(float(dx[top+4:bottom-3,k].mean()) for k in range(right-3,right+2))
                    h=max(float(dy[k,left+4:right-3].mean()) for k in range(bottom-3,bottom+2))
                    if min(v,h)<9:continue
                    vout=float(dx[bottom+3:min(406,bottom+22),right-1].mean())
                    hout=float(dy[bottom-1,right+3:min(720,right+27)].mean())
                    localized=min(v-vout*.65,h-hout*.65)
                    if localized<4:continue
                    score=len(found)*10+min(v,h)+localized-abs(rw/rh-1.78)*5
                    rect=(left/720,top/406,rw/720,rh/406)
                    if flipx:rect=(1-rect[0]-rect[2],rect[1],rect[2],rect[3])
                    if flipy:rect=(rect[0],1-rect[1]-rect[3],rect[2],rect[3])
                    if best is None or score>best[0]:best=(score,rect)
    if best is None:return ()
    return best[1]

def profile_detector(cv2,path):
    p=Path(path).with_name('haarcascade_profileface.xml')
    if p.is_file():
        d=cv2.CascadeClassifier(str(p))
        if not d.empty():return d
    return None

def find_faces(gray,detector,profile=None,neighbors=4):
    import cv2
    im=cv2.equalizeHist(gray)
    raw=list(detector.detectMultiScale(im,1.1,neighbors,minSize=(22,22)))
    if profile is not None:
        for flip in (False,True):
            for x,y,w,h in profile.detectMultiScale(im[:,::-1] if flip else im,1.1,neighbors,minSize=(22,22)):
                if flip:x=im.shape[1]-x-w
                if not any(abs(x+w/2-a-c/2)<max(w,c)*.65 and abs(y+h/2-b-d/2)<max(h,d)*.65 for a,b,c,d in raw):raw.append((x,y,w,h))
    return raw

def local_face_motion(frames,i,box):
    """Motion in a fixed face ROI, minus global brightness changes.
    This is temporal evidence, not proof of liveness or identity."""
    import numpy as np
    h,w=frames.shape[1:];x,y,bw,bh=box
    l=max(0,round(x+bw*.16));r=min(w,round(x+bw*.84))
    t=max(0,round(y+bh*.15));b=min(h,round(y+bh*.85))
    if r-l<8 or b-t<8:return 0.
    ref=frames[i,t:b,l:r].astype('float32');scores=[]
    for j in (i-2,i-1,i+1,i+2):
        if not 0<=j<len(frames):continue
        delta=frames[j,t:b,l:r].astype('float32')-ref
        delta-=np.median(delta)
        scores.append(float(np.mean(np.abs(delta)>12)))
    return max(scores,default=0.)


def context_camera_policy(advice,duration):
    # A face seen in the reacted video cannot establish a webcam. Explicit
    # full-screen/absent-camera advice vetoes invented inset geometry.
    solo=sum(a['end']-a['start'] for a in advice if a['mode']=='solo' and not a['camera'] and a['confidence']>=.90)
    absent=sum(a['end']-a['start'] for a in advice if a['mode']=='content' and not a['camera'] and a['confidence']>=.93)
    known=[tuple(a['camera']) for a in advice if a['camera'] and a['mode'] in ('reaction','group','reaction_large','content') and a['confidence']>=.90]
    # Explicit single-camera evidence outweighs a guessed inset, unless
    # a genuine split is also described in the same clip.
    return (not known and (solo>=duration*.45 or absent>=duration*.80)),known


def same_camera(a,b):
    # Overlap rather than matching any face anywhere in the source.
    x,y,w,h=a;u,v,r,s=b
    inter=max(0,min(x+w,u+r)-max(x,u))*max(0,min(y+h,v+s)-max(y,v))
    return inter/max(1e-9,w*h+r*s-inter)>=.40


def track_subject(source,start,duration,region=(),cancel_event=None):
    """Sample the original video in order; follow face and body motion through short occlusions.
    Return smoothed horizontal focus keyframes. No facial identity recognition.
    """
    import cv2,numpy as np
    from .camera_single import resolve_haar_cascade
    path=resolve_haar_cascade(cv2)
    if not path:return (),0.,False
    detector=cv2.CascadeClassifier(path);profile=profile_detector(cv2,path)
    if detector.empty():return (),0.,False
    # Decode once, not a separate expensive seek for every observation.
    W,H=384,216;fps=2
    # Keep the process and the amount of memory bounded.
    args=['ffmpeg','-v','error','-nostdin','-threads','2','-ss',f"{max(0,start):.6f}",'-i',str(source),'-t',f"{duration:.6f}",'-an','-vf',f'fps={fps},scale={W}:{H}:flags=fast_bilinear,format=gray','-f','rawvideo','pipe:1']
    if cancel_event is not None and cancel_event.is_set():raise InterruptedError()
    try:r=subprocess.run(args,capture_output=True,timeout=100)
    except subprocess.TimeoutExpired:return (),0.,False
    if r.returncode:return (),0.,False
    if cancel_event is not None and cancel_event.is_set():raise InterruptedError()
    n=min(len(r.stdout)//(W*H),math.ceil(duration*fps)+1)
    if n<2:return (),0.,False
    frames=np.frombuffer(r.stdout[:n*W*H],np.uint8).reshape(n,H,W)
    x,y,bw,bh=region or (0.,0.,1.,1.)
    l,t=int(x*W),int(y*H);rr,bb=min(W,round((x+bw)*W)),min(H,round((y+bh)*H))
    if min(rr-l,bb-t)<20:return (),0.,False
    crops=frames[:,t:bb,l:rr];rh,rw=crops.shape[1:]
    bg=np.median(crops[::max(1,n//24)],axis=0).astype('float32')
    stable=float(np.mean(np.median(np.abs(crops[::max(1,n//24)].astype('float32')-bg),axis=0)<9))
    observations=[];last=None;group_hits=0
    for i,im in enumerate(crops):
        if cancel_event is not None and cancel_event.is_set():raise InterruptedError()
        if i%2:observations.append(None);continue
        ratio=max(1.,min(2.5,384/rw));z=cv2.resize(im,None,fx=ratio,fy=ratio)
        faces=find_faces(z,detector,None,4)
        if not faces:faces=find_faces(z,detector,profile,4)
        faces=[(a/ratio,b/ratio,c/ratio,d/ratio) for a,b,c,d in faces if c/z.shape[1]>.065 and d/z.shape[0]>.08]
        # Reject fixed portraits and decorative objects, even when the face
        # detector returns high confidence. Stationary real people are bridged
        # by previously established live anchors, not replaced by another face.
        # Once a moving face establishes an anchor, keep a stationary
        # detection near that anchor rather than drifting toward background motion.
        faces=[f for f in faces if local_face_motion(crops,i,f)>=.065 or
               (last is not None and abs((f[0]+f[2]/2)/rw-last)<.12)]
        if not faces:observations.append(None);continue
        moving=[]
        for a,b,c,d in faces:
            l0,t0=max(0,int(a)),max(0,int(b));r0,b0=min(rw,round(a+c)),min(rh,round(b+d))
            patch=im[t0:b0,l0:r0].astype('float32')
            if patch.size and float(np.abs(patch-bg[t0:b0,l0:r0]).mean())>9:moving.append((a+c/2)/rw)
        if len(moving)>=2 and max(moving)-min(moving)>.22:group_hits+=1
        f=max(faces,key=lambda b:b[2]*b[3] * (1. if last is None else 1/(1+3*abs((b[0]+b[2]/2)/rw-last))))
        last=(f[0]+f[2]/2)/rw
        observations.append((last,(f[1]+f[3]/2)/rh,f[2]/rw))
    anchors=[(i,o) for i,o in enumerate(observations) if o is not None]
    if len(anchors)<2:return (),0.,False
    # Median background only used in stable studio scenes (not gameplay).
    anchor_x=float(np.median([o[0] for _,o in anchors]))
    current=anchors[0][1][0];out=[];prev=None
    for i,im in enumerate(crops):
        o=observations[i]
        if o is not None:target=o[0]
        else:
            # A torso can be visible while a face is above the source frame.
            # Use localized motion/foreground, not a different decorative face.
            cur=im.astype('float32')
            delta=np.abs(cur-bg)
            motion=np.maximum(np.abs(cur-crops[max(0,i-2)].astype('float32')),np.abs(cur-crops[min(n-1,i+2)].astype('float32')))
            mask=(delta>20).astype('uint8')
            mask=cv2.morphologyEx(mask,cv2.MORPH_OPEN,np.ones((3,3),np.uint8))
            mask=cv2.morphologyEx(mask,cv2.MORPH_CLOSE,np.ones((7,7),np.uint8))
            num,labels,stats,centers=cv2.connectedComponentsWithStats(mask)
            choices=[]
            for j in range(1,num):
                a,b,c,d,area=stats[j];cx=centers[j][0]/rw
                if .008*rw*rh<=area<=.60*rw*rh and d>=rh*.18 and abs(cx-current)<.32:
                    region_pixels=labels[b:b+d,a:a+c]==j
                    evidence=motion[b:b+d,a:a+c][region_pixels]
                    if evidence.size:
                        moving=float(np.mean(evidence>12))
                        # Static chair/poster differences are not a person's motion.
                        if moving>=.10:choices.append((area*moving/(1+.4*abs(cx-current)),cx))
            target=max(choices)[1] if choices else current
            if choices and i==0:
                if anchors[0][0]<=round(fps*2):
                    # A nearby real detection outranks bright movement in chat
                    # or at the edge at the first frame of a scene.
                    target=current
                else:
                    current=target
        # Limited pan speed and deadband prevent jitter.
        delta=target-current
        if abs(delta)>.018:
            # Reacquire a directly observed subject faster than uncertain motion.
            limit=.23 if o is not None and abs(delta)>.16 else .11
            corroborated=(i<=8*fps and o is not None and i+2<n and
                          observations[i+2] is not None and abs(observations[i+2][0]-o[0])<.07)
            if corroborated and abs(delta)>.16:
                limit=.36
            gain=.92 if corroborated else .88 if o is not None else .68
            current+=max(-limit,min(limit,delta*gain))
        out.append((min(duration,i/fps),x+bw*max(0.,min(1.,current))))
    # Keep enough keyframes for motion, but bound FFmpeg expression depth.
    if len(out)<=90:
        keyframes=out
    else:
        opening=min(round(8*fps)+1,len(out))
        # Preserve dense opening response; distribute the remaining keys
        # across the rest of the clip without raising expression depth.
        tail=90-opening
        keyframes=out[:opening]+[out[round(opening+(len(out)-1-opening)*i/(tail-1))]
                                  for i in range(tail)]
    return tuple(keyframes),len(anchors)/max(1,math.ceil(n/2)),stable>=.55 and group_hits/max(1,len(anchors))<.20

def text_overlay_rows(gray):
    """Detect a persistent column of text-like, regularly spaced chat rows.

    Use short, fragmented bright/dark glyph strokes, not OCR or a fixed
    platform/corner. A label or subtitles alone do not qualify.
    """
    import cv2,numpy as np
    h,w=gray.shape
    if h<46 or w<54:return False
    strip=min(94,max(37,round(w*.64)))
    kernel=np.ones((5,5),np.uint8)
    for left in {2,w-strip-2}:
        roi=gray[3:-3,left:left+strip]
        for operation in (cv2.MORPH_TOPHAT,cv2.MORPH_BLACKHAT):
            active=cv2.morphologyEx(roi,operation,kernel)>=21
            counts=active.sum(axis=1)
            transitions=np.count_nonzero(np.diff(active,axis=1),axis=1)
            score=np.where((counts>=max(11,strip*.29))&(transitions>=8),counts,0)
            peaks=np.array([y for y,q in enumerate(score) if q and q>=max(score[max(0,y-3):y+4])])
            if len(peaks)<5:continue
            # A stack must span most of a small inset, with few missing rows.
            # Fractional pitches handle the 640px analysis resize.
            for pitch in np.arange(7.,19.01,.5):
                for first in peaks[:min(12,len(peaks))]:
                    steps=np.rint((peaks-first)/pitch).astype('int32')
                    near=(steps>=0)&(np.abs(peaks-first-steps*pitch)<=1.65)
                    hsteps=np.unique(steps[near])
                    if len(hsteps)>=5 and hsteps[-1]*pitch>=h*.42 and len(hsteps)/(1+hsteps[-1])>=.77:
                        return True
    return False



def _wide_upper_corner_has_seam(stack, x0, y0, x1, y1):
    """A large upper-corner crop needs an edge of its own, not room texture."""
    import numpy as np
    height, width = stack.shape[1:]
    if y0 > 7 or not (x0 <= 7 or x1 >= width-7) or x1-x0 < .25*width:
        return True
    # Follow a single line in the frame, not whichever neighboring room edge
    # happens to be strongest on each sample. One decisive exposed edge suffices.
    side = x1 if x0 <= 7 else x0
    edges = [
        np.abs(np.diff(stack[:, y0+8:y1-8, side-5:side+6], axis=2)).transpose(0,2,1),
        np.abs(np.diff(stack[:, y1-5:y1+6, x0+8:x1-8], axis=1)),
    ]
    for edge in edges:
        if edge.shape[1]<2 or edge.shape[2]<25:
            continue
        fraction = (edge >= 15).mean(axis=2)
        support = (fraction >= .64).mean(axis=0)
        if float(support.max()) >= .57:
            return True
    return False

def verified_webcams(source,start,duration,candidates,advice=(),cancel_event=None,role_samples=None,*,extra=False,_weak_corner=False):
    """Rank real insets using repeated facial evidence, not circular HUD/border geometry."""
    import cv2,numpy as np
    from .camera_single import resolve_haar_cascade
    path=resolve_haar_cascade(cv2)
    if not path:return []
    detector=cv2.CascadeClassifier(path);profile=profile_detector(cv2,path);cap=cv2.VideoCapture(str(source));frames=[]
    try:
        for frac in (.03,.17,.31,.48,.64,.81,.96):
            if cancel_event is not None and cancel_event.is_set():raise InterruptedError()
            cap.set(cv2.CAP_PROP_POS_MSEC,(start+duration*frac)*1000)
            ok,f=cap.read()
            if ok:
                if f.shape[1]<f.shape[0]:return []
                gray=cv2.cvtColor(cv2.resize(f,(640,360)),cv2.COLOR_BGR2GRAY)
                frames.append(gray)
                if role_samples is not None:
                    role_samples.append((duration*frac,gray))
    finally:cap.release()
    if len(frames)<3:return []
    candidates=list(candidates)
    for hint in advice:
        if hint.get('camera'):candidates.append(tuple(hint['camera']))
    # Rounded inset boxes on each corner, including large IRL facecams.
    for w,h in ((.42,.42),(.34,.34),(.28,.34),(.28,.28),(.22,.28),(.22,.22),(.36,.28)):
        for x in (.004,1-w-.004):
            for y in (.004,1-h-.004):candidates.append((x,y,w,h))
    if extra:
        for w,h in ((.25,.25),(.22,.22),(.30,.30),(.36,.35),(.27,.34)):
            candidates.extend((((1-w)/2,0,w,h),(0,(1-h)/2,w,h),(1-w,(1-h)/2,w,h)))
    if _weak_corner:
        # Narrow second pass only if normal verification found no camera.
        # A dark webcam can have a soft right/left seam despite an unmistakable
        # bottom border; sample plausible small top corners separately so
        # a rejected approximate rectangle cannot suppress the better one.
        candidates=[(x,0.,w,h) for w,h in ((.245,.27),(.27,.29),(.22,.24))
                    for x in (0.,1-w)]
    stack=np.stack(frames).astype('float32')
    dx=np.percentile(np.abs(np.diff(stack,axis=2)),65,axis=0)
    dy=np.percentile(np.abs(np.diff(stack,axis=1)),65,axis=0)
    def refine(c):
        x,y,w,h=c;x0,y0=round(x*640),round(y*360);x1,y1=round((x+w)*640),round((y+h)*360)
        # Border coordinates can be off by 10-20 px in a Gemini/legacy proposal.
        # Snap only near a genuine persistent rectangular edge; never infer a box
        # from a circular HUD.
        def peak(indices,fn):
            return max(indices,key=fn,default=None)
        if x0<35:x0=0
        if y0<25:y0=0
        if x1>605:x1=640
        if y1>335:y1=360
        if x0==0 and 50<x1<310:
            k=peak(range(max(32,x1-20),min(320,x1+20)),lambda k:float(dx[y0+8:y1-8,k].mean()))
            if k is not None:x1=k+1
        elif x1==640 and 330<x0<590:
            k=peak(range(max(320,x0-20),min(608,x0+20)),lambda k:float(dx[y0+8:y1-8,k].mean()))
            if k is not None:x0=k+1
        if y0==0 and 32<y1<190:
            k=peak(range(max(24,y1-15),min(200,y1+15)),lambda k:float(dy[k,x0+8:x1-8].mean()))
            if k is not None:y1=k+1
        elif y1==360 and 170<y0<328:
            k=peak(range(max(160,y0-15),min(336,y0+15)),lambda k:float(dy[k,x0+8:x1-8].mean()))
            if k is not None:y0=k+1
        if extra and x0>35 and x1<605:
            for which,point in ((0,x0),(1,x1)):
                k=peak(range(point-14,point+14),lambda k:float(dx[y0+8:y1-8,k].mean()))
                if k is not None:
                    if which:x1=k+1
                    else:x0=k+1
        if extra and y0>25 and y1<335:
            for which,point in ((0,y0),(1,y1)):
                k=peak(range(point-12,point+12),lambda k:float(dy[k,x0+8:x1-8].mean()))
                if k is not None:
                    if which:y1=k+1
                    else:y0=k+1
        return (x0/640,y0/360,(x1-x0)/640,(y1-y0)/360)
    tested=[];rank=[];overlay_score=None
    for proposal in candidates:
        if proposal[2]*640<30 or proposal[3]*360<25:continue
        c=refine(proposal)
        if any(max(abs(a-b) for a,b in zip(c,t))<.025 for t in tested):continue
        tested.append(c)
        x,y,w,h=c
        if w*h>.23 or not .07<=w<=.48 or not .08<=h<=.50:continue
        # Reject near-square circular HUDs and implausibly narrow candidates.
        # Geometry alone is never sufficient: repeated moving faces remain mandatory.
        if not 1.20 <= (w*640)/(h*360) <= 2.85:continue
        x0,y0=round(x*640),round(y*360);x1,y1=min(640,round((x+w)*640)),min(360,round((y+h)*360))
        if min(x1-x0,y1-y0)<20:continue
        sides=[]
        if x0>5:sides.append(float(dx[y0+8:y1-8,x0-1].mean()))
        if x1<635:sides.append(float(dx[y0+8:y1-8,x1-1].mean()))
        if y0>5:sides.append(float(dy[y0-1,x0+8:x1-8].mean()))
        if y1<355:sides.append(float(dy[y1-1,x0+8:x1-8].mean()))
        strength=sorted(sides,reverse=True)[1] if len(sides)>1 else 0
        if extra:
            # A closed local frame must have strong boundary evidence on
            # every exposed edge, not an internal seam of the game.
            if len(sides)<2 or min(sides)<14:continue
        if strength<7:continue
        if not _wide_upper_corner_has_seam(stack,x0,y0,x1,y1):continue
        # A static map/HUD must not count as a camera. Genuine webcam pixels change.
        crops=[f[y0:y1,x0:x1].astype('float32') for f in frames]
        movement=float(np.median([np.abs(a-b).mean() for a,b in zip(crops,crops[1:])]))
        if movement<3:continue
        if _weak_corner:
            outside=np.ones((360,640),dtype=bool)
            outside[y0:y1,x0:x1]=False
            outside_motion=float(np.median([np.abs(a-b)[outside].mean() for a,b in zip(stack,stack[1:])]))
            if movement<max(4.,2.0*outside_motion):continue
        edges=sum(int(_edge_present(f,c)) for f in frames)
        if not _weak_corner and (not extra or min(sides)<17) and edges<2:continue
        hits=[];patches=[];motion_hits=0
        for fi,f in enumerate(frames):
            roi=f[y0:y1,x0:x1];scale=3 if strength>=13 else 2;z=cv2.resize(roi,None,fx=scale,fy=scale)
            boxes=find_faces(z,detector,None,3)
            if not len(boxes):boxes=find_faces(z,detector,profile,2 if strength>=13 else 3)
            eligible=[(a,b,bw,bh) for a,b,bw,bh in boxes if bw/z.shape[1]>=.075 and bw/z.shape[1]<=.9 and bh/z.shape[0]>=.13]
            if eligible:
                hit=max(eligible,key=lambda b:b[2]*b[3]);hits.append(hit)
                a,b,fw,fh=hit;patch=z[b:b+fh,a:a+fw]
                if local_face_motion(stack,fi,(x0+a/scale,y0+b/scale,fw/scale,fh/scale))>=.08:motion_hits+=1
                if patch.size:patches.append(cv2.resize(patch,(32,32)).astype('float32'))
        # Strong persistent rectangular borders allow a profile/occlusion
        # case with two detections; weak geometry needs repeated evidence.
        if extra and min(sides)>=17 and len(hits)<2:continue
        if _weak_corner:
            # Do not lower the global edge guard. Only corroborate the weak
            # seam with repeated moving faces and strong orthogonal geometry.
            if (len(frames)<7 or len(hits)<6 or motion_hits<5
                    or x0>5 and x1<635 or y0>5 or len(sides)!=2
                    or not .22<=w<=.30 or not .22<=h<=.32
                    or strength<9. or max(sides)<40.):continue
        elif (not extra or min(sides)<17) and (edges<2 or (len(hits)<max(3,math.ceil(len(frames)*.57)) and not (len(hits)>=2 and edges>=4 and strength>=11))):continue
        # A moving scene around a static printed photo is not a live webcam.
        facial_motion=float(np.median([np.abs(a-b).mean() for a,b in zip(patches,patches[1:])])) if len(patches)>1 else 0
        if facial_motion<3 or motion_hits<(1 if extra and min(sides)>=17 else 2):continue
        # Prefer full inset, with border evidence and enough space around the face.
        score=len(hits)*12+motion_hits*4+edges*1.6+min(movement,28)*.08+w*h*12+min(strength,40)*.35
        if extra:score+=2.7*min(55,min(sides))
        # Emotes and avatars in scrolling chat can pass face and motion checks.
        # Reject only recurrent, vertically distributed text; a label or a
        # subtitle within a real webcam does not establish a chat overlay.
        if sum(text_overlay_rows(f[y0:y1,x0:x1]) for f in frames)>=max(3,math.ceil(len(frames)*.55)):
            overlay_score=score if overlay_score is None else max(score,overlay_score)
            continue
        rank.append((score,c))
    result=rank_verified_insets(rank,overlay_score)
    if not result and overlay_score is None and not extra and not _weak_corner and duration>=20:
        return verified_webcams(source,start,duration,(),advice,cancel_event,extra=False,_weak_corner=True)
    return [refine_camera_seams(c,frames) for c in result]


def rank_verified_insets(rank,overlay_score=None):
    if not rank:return []
    rank=sorted(rank,reverse=True)
    # An IRL shot with a clearly rejected chat panel can still contain
    # other people in the main video. Do not invent a weaker inset from them.
    # A separately verified, stronger webcam remains eligible.
    if overlay_score is not None and rank[0][0]<=overlay_score:return []
    best=rank[0][1]
    return [best]+[c for score,c in rank[1:] if score>=rank[0][0]-.5 and not _inside((c[0]+c[2]/2,c[1]+c[3]/2,0,0),best) and not _inside((best[0]+best[2]/2,best[1]+best[3]/2,0,0),c)]

def unconfirmed_corner_over_stable_subject(camera, confirmed, track):
    """A tiny edge-only box must not steal a clearly tracked solo presenter."""
    if not camera or not track:return False
    x,y,w,h=camera
    if w>.28 or h>.24 or not (x<.025 or x+w>.975) or not (y<.025 or y+h>.975):
        return False
    if any(n and same_camera(camera, box) for box,n in confirmed.items()):
        return False
    focus,coverage,single=track
    if not single or coverage<.65 or len(focus)<5:
        return False
    safe=sum(.24<=cx<=.76 and not x-.04<=cx<=x+w+.04 for _,cx in focus)
    return safe/len(focus)>=.80


def main_group_with_small_upper_inset(camera, observations, duration, stable_background=0.):
    # If the original full-width shot consistently contains a dominant group
    # and its tiny upper corner is another video, do not enlarge the corner
    # over the main scene. Ambiguous/single-face sources keep the old layout.
    if not camera or duration<20 or len(observations)<12:return False
    x,y,w,h=camera
    if not (w<=.31 and h<=.30 and y<=.075 and (x<.08 or x+w>.92)):return False
    hit=[];pair=[];centers=[]
    for t,faces in observations:
        main=[f for f in faces if f[1]+f[3]/2>=y+h+.035 and not _inside(f,camera)]
        large=[f for f in main if f[2]>=.135 and f[3]>=.235 and .23<=f[0]+f[2]/2<=.77]
        if not large:continue
        hit.append(t); f=max(large,key=lambda z:z[2]*z[3]); centers.append(f[0]+f[2]/2)
        if any(g[2]>=.085 and g[3]>=.145 and abs(f[0]+f[2]/2-g[0]-g[2]/2)>=.22 and abs(f[1]+f[3]/2-g[1]-g[3]/2)<.27 for f in large for g in main):
            pair.append(t)
    if len(hit)<max(7,math.ceil(len(observations)*.36)):return False
    if hit[-1]-hit[0]<duration*.55 or not all(any(lo*duration<=t<hi*duration for t in hit) for lo,hi in ((0,.34),(.34,.67),(.67,1.01))):return False
    if len(pair)>=max(3,math.ceil(len(observations)*.12)) and pair[-1]-pair[0]>=duration*.30:return True
    # A stationary real scene with repeated on-screen participants can
    # corroborate a dark/partly occluded guest that Haar only sees occasionally.
    # A changing game/TV background or isolated second face cannot do this.
    mid=sorted(centers)[len(centers)//2]
    steady=sum(abs(x-mid)<=.13 for x in centers)/len(centers)
    if (stable_background>=.77 and steady>=.76 and len(hit)>=max(9,math.ceil(len(observations)*.44))
            and len(pair)>=3 and pair[-1]-pair[0]>=duration*.17):
        return True
    # If the same second person keeps reappearing at the side between
    # simultaneous detections, allow short occlusions of the main face.
    if (stable_background<.85 or steady<.88 or len(hit)<max(12,math.ceil(len(observations)*.53))
            or len(pair)<2 or pair[-1]-pair[0]<duration*.11):
        return False
    side=[[],[]]
    for t,faces in observations:
        for f in faces:
            cx=f[0]+f[2]/2; cy=f[1]+f[3]/2
            if not _inside(f,camera) and f[2]>=.10 and f[3]>=.18 and cy>y+h+.10 and abs(cx-mid)>=.35:
                side[int(cx>mid)].append(t)
    return any(len(set(seen))>=4 and max(seen)-min(seen)>=duration*.15 for seen in side)

def reference_background_stability(role_samples,camera):
    if len(role_samples)<6 or not camera or camera[1]+camera[3]>.40:return 0.
    import cv2,numpy as np
    x,y,w,h=camera
    # Use only the original main image below the overlay; ignore the live inset.
    frames=np.stack([cv2.resize(g[round((y+h+.04)*g.shape[0]):,:],(160,64)) for _,g in role_samples]).astype('float32')
    med=np.median(frames,axis=0)
    return float(np.mean(np.median(np.abs(frames-med),axis=0)<9))

def _analyze_base(source,start,duration,cameras=(),lines=(),preference='auto',cancel_event=None,audio_path=None,context=None,composition_samples=None):
    import cv2
    cv2.setNumThreads(2)
    import numpy as np
    from .camera_single import resolve_haar_cascade
    path=resolve_haar_cascade(cv2)
    if not path:raise RuntimeError('Detector facial indisponível')
    detector=cv2.CascadeClassifier(path);profile=profile_detector(cv2,path)
    cap=cv2.VideoCapture(str(source))
    if not cap.isOpened() or detector.empty():
        cap.release();raise RuntimeError('Detector de cenas indisponível')
    samples=[];previous=None;last_cam=();misses=0;peaks=audio_impacts(audio_path)
    needs_fresh_inset=False
    stale_inset_seen=False
    count=max(3,min(91,math.ceil(duration/3.5)+1));deadline=time.monotonic()+85
    preference=normalize_preference(preference)
    base_candidates=[tuple(map(float,c[3:7])) for c in cameras if c and len(c)>=7]
    advice=validate_context(context,duration) if preference=='auto' else []
    veto,known=context_camera_policy(advice,duration)
    role_samples=[] if preference=='auto' and not known else None
    base_candidates=verified_webcams(source,start,duration,base_candidates,advice,cancel_event,role_samples)
    if base_candidates:veto=False
    # Semantic suggestions cannot override verified local camera geometry.
    # Do not intersect a true webcam with an unverified map/HUD rectangle.
    recovered=base_candidates[0] if base_candidates else ()
    room_refs=[inset_signature(gray,recovered) for _,gray in role_samples or []] if len(base_candidates)==1 else []
    room_refs=[sig for i,sig in enumerate(room_refs)
               if same_inset_pixels(sig,room_refs[:i]+room_refs[i+1:])]

    full_track=None
    if preference in ('auto','layout_solo') and not recovered:
        full_track=track_subject(source,start,duration,cancel_event=cancel_event)
        focus,coverage,single=full_track
        # A confirmed webcam takes priority over a larger face in the content.
        # Without one, only a stable scene with temporal evidence gets a solo crop.
        outside=(sum(not recovered[0]-.03<=x<=recovered[0]+recovered[2]+.03 for _,x in focus)/max(1,len(focus))) if recovered else 1.
        # A large central body track in a stable studio is better evidence
        # than a corner-pattern guess. Never override a described real webcam.
        if focus and coverage>=.12 and (single or veto) and not recovered:
            cap.release()
            return [Scene(0,duration,'solo',focus=focus,preserve=not single or bool(veto))]


    try:
        from scenedetect.detectors import ContentDetector
        shot_detector=ContentDetector(threshold=39.,min_scene_len=1)
    except (ImportError,OSError):
        shot_detector=None
    shot_times=[]
    main_observations=[]
    prior_thumb=None
    prior_t=0.
    deadline=time.monotonic()+85
    try:
        points={min(duration-.05,duration*i/(count-1)) for i in range(count)}
        for item in advice:
            if len(points)>=105:break
            points.update((min(duration-.05,item['start']+.35),max(0,item['end']-.35)))
        for t in sorted(points):
            if cancel_event is not None and cancel_event.is_set():raise InterruptedError()
            if time.monotonic()>deadline:break
            hint=next((a for a in advice if a['start']<=t<a['end']),None)
            candidates=list(base_candidates)
            if not recovered and hint and not hint['camera'] and hint['mode']=='solo' and hint['confidence']>=.90:
                candidates=[]
                last_cam=();misses=0
            scene_recovered=candidates[0] if candidates else ()

            cap.set(cv2.CAP_PROP_POS_MSEC,(start+max(0,t))*1000)
            ok,frame=cap.read()
            if not ok:continue
            h,w=frame.shape[:2]
            scale=min(1,640/w);small=cv2.resize(frame,(max(2,round(w*scale)),max(2,round(h*scale))),interpolation=cv2.INTER_AREA)
            gray=cv2.cvtColor(small,cv2.COLOR_BGR2GRAY);hh,ww=gray.shape
            thumb=cv2.resize(small,(160,90),interpolation=cv2.INTER_AREA)
            if shot_detector is not None:
                cut=bool(shot_detector.process_frame(len(samples),thumb))
            else:
                cut=prior_thumb is not None and float(cv2.absdiff(thumb,prior_thumb).mean())>=55.
            if cut and prior_thumb is not None:
                shot_times.append((prior_t+t)/2)
                if preference=='auto' and scene_recovered:
                    # A rectangle at the same coordinates may become a clock,
                    # chat/HUD, or simply a background after a scene change.
                    # Do not widen/duplicate it as a participant until local
                    # facial evidence re-confirms the new shot.
                    needs_fresh_inset=True
                    last_cam=();misses=0
            prior_thumb,prior_t=thumb,t
            raw=find_faces(gray,detector,profile,4)
            faces=[(x/ww,y/hh,bw/ww,bh/hh) for x,y,bw,bh in raw]
            faces.sort(key=lambda f:f[0]+f[2]/2)
            for c in candidates:
                x,y,bw,bh=c;x0,y0=max(0,int(x*ww)),max(0,int(y*hh));x1,y1=min(ww,round((x+bw)*ww)),min(hh,round((y+bh)*hh))
                roi=cv2.cvtColor(frame[max(0,int(y*h)):min(h,round((y+bh)*h)),max(0,int(x*w)):min(w,round((x+bw)*w))],cv2.COLOR_BGR2GRAY) if x1>x0 and y1>y0 else gray[0:0,0:0]
                if min(roi.shape,default=0)<12:continue
                rh,rw=roi.shape;ratio=min(3.,320/max(rh,rw));zoom=cv2.resize(roi,(max(1,round(rw*ratio)),max(1,round(rh*ratio))))
                for u,v,fw,fh in find_faces(zoom,detector,profile,4):
                    f=(x+u/ratio/w,y+v/ratio/h,fw/ratio/w,fh/ratio/h)
                    if not any(abs(f[0]+f[2]/2-g[0]-g[2]/2)<.045 and abs(f[1]+f[3]/2-g[1]-g[3]/2)<.055 for g in faces):faces.append(f)
            faces.sort(key=lambda f:f[0]+f[2]/2)
            if composition_samples is not None:
                composition_samples.append((t,tuple(faces),gray.copy()))
            full_faces=prominent_full_frame_faces(faces,scene_recovered)
            current_inset_visible=(
                any(_inside(f,c) for f in faces for c in candidates)
                if needs_fresh_inset else
                any(frame_webcam_visible(gray,c,hint) for c in candidates)
            )
            same_room=bool(room_refs and scene_recovered and
                           (same_inset_pixels(inset_signature(gray,scene_recovered),room_refs)
                            or isolated_verified_inset(gray,scene_recovered)))
            current_inset_visible=current_inset_visible or same_room
            full_switch=(preference in ('auto','layout_solo') and bool(scene_recovered and full_faces)
                         and not current_inset_visible)
            if full_switch:
                candidates=[]
                scene_recovered=()
                last_cam=();misses=0
            cam=max((c for c in candidates if any(_inside(f,c) for f in faces)),key=lambda c:(sum(_inside(f,c) for f in faces),c==last_cam),default=())
            # If two separate validated camera rectangles contain real faces,
            # preserve the original group region instead of isolated guessed faces.
            verified=[c for c in candidates if any(_inside(f,c) for f in faces)]
            if len(verified)>1:
                distinct=[verified[0]]
                for c in verified[1:]:
                    if all(not _inside((c[0]+c[2]/2,c[1]+c[3]/2,0,0),v) and not _inside((v[0]+v[2]/2,v[1]+v[3]/2,0,0),c) for v in distinct):distinct.append(c)
                if len(distinct)>1:
                    l=min(c[0] for c in distinct);top=min(c[1] for c in distinct)
                    r=max(c[0]+c[2] for c in distinct);bottom=max(c[1]+c[3] for c in distinct)
                    # Avoid treating opposite corners with a whole game between them as a group crop.
                    if (r-l)*(bottom-top)<=.55:cam=(l,top,r-l,bottom-top)
            if not cam and same_room and scene_recovered:
                cam=scene_recovered
            if cam:
                last_cam=cam;misses=0
                needs_fresh_inset=False
            elif needs_fresh_inset:
                stale_inset_seen=True
                misses+=1
            elif last_cam and misses<2 and _edge_present(gray,last_cam):
                cam=last_cam;misses+=1
            else:misses+=1
            # A persistent detected webcam rectangle can survive short facial occlusion.
            if not cam and not needs_fresh_inset and len(candidates)==1 and _edge_present(gray,candidates[0]) and not any(f[2]>=.22 for f in faces):cam=candidates[0]
            if not cam and not needs_fresh_inset and frame_webcam_visible(gray,scene_recovered,hint):cam=scene_recovered

            if preference=='auto' and recovered and not known:
                main_observations.append((max(0,t),tuple(faces)))
            # Prominent faces or faces inside confirmed webcam rectangles only.
            faces=tuple(f for f in faces if _inside(f,cam)) if cam else (full_faces if full_switch else ())
            # Without a validated webcam, only the temporal full-scene track
            # can establish a subject. Never zoom into a single raw face hit.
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
            impact=any(abs(t-(i*2+1))<=2.5 for i in peaks)
            mode=choose_mode(faces,cam,inside,outside,speech,impact=impact)
            if hint:mode,cam=contextual_mode(mode,faces,cam,hint)
            if preference.startswith('layout_'):mode=safe_mode(preference[7:],faces,cam)
            elif preference=='single':mode=safe_mode('solo',faces,cam)
            elif preference=='full':mode='content'
            elif preference in ('left','right'):mode=safe_mode('reaction',faces,cam)
            if h>w*1.32 and preference in ('auto','full'):mode='content'
            samples.append((max(0,t),mode,faces,cam))
    finally:cap.release()
    if len(samples)<2:
        if recovered:return [Scene(0,duration,'reaction',(),recovered)]
        raise RuntimeError('Amostras de cena insuficientes')
    # Require repeated facial confirmation of a rectangle before its geometry
    # can be reused across temporarily missed detections.
    confirmed={}
    for _,_,fs,cam in samples:
        if cam and any(_inside(f,cam) for f in fs):confirmed[cam]=confirmed.get(cam,0)+1
    if (preference=='auto' and recovered and not known and full_track is None
            and recovered[2]<=.28 and recovered[3]<=.24
            and (recovered[0]<.025 or recovered[0]+recovered[2]>.975)
            and (recovered[1]<.025 or recovered[1]+recovered[3]>.975)
            and not any(n and same_camera(recovered,c) for c,n in confirmed.items())):
        full_track=track_subject(source,start,duration,cancel_event=cancel_event)
    if preference=='auto' and unconfirmed_corner_over_stable_subject(recovered,confirmed,full_track):
        return [Scene(0,duration,'solo',focus=full_track[0])]
    cleaned=[]
    for t,mode,fs,cam in samples:
        if cam and not (recovered and max(abs(a-b) for a,b in zip(cam,recovered))<.035) and not any(n>=2 and max(abs(a-b) for a,b in zip(cam,c))<.05 for c,n in confirmed.items()):
            cam=();fs=tuple(f for f in fs if f[2]>=.13)
            mode=choose_mode(fs,cam)
        cleaned.append((t,mode,fs,cam))
    refine=layout_boundary_refiner(source,start,cancel_event=cancel_event) if preference=='auto' else None
    plan=stable_plan(cleaned,duration,scene_cuts=shot_times,refine_boundary=refine)
    # A verified inset must survive sparse or alternating face detections.
    # Keep explicit solo/full choices untouched.
    if recovered and preference=='auto' and not stale_inset_seen and not any(sc.camera for sc in plan):
        plan=[Scene(0,duration,'reaction',(),recovered,preserve=True)]
    from dataclasses import replace
    if (role_samples and recovered and len(base_candidates)==1
            and not main_group_with_small_upper_inset(recovered,main_observations,duration)):
        # Merge the already-sought anchors; a capped pass on a slower device
        # may otherwise never see the last third of a high-resolution clip.
        for t,gray in role_samples:
            if not any(abs(t-q)<=1.2 for q,_ in main_observations):
                main_observations.append((t,tuple((x/640,y/360,w/640,h/360)
                  for x,y,w,h in find_faces(gray,detector,profile,4))))
        main_observations.sort(key=lambda z:z[0])
    if (preference=='auto' and not known and len(base_candidates)==1
            and main_group_with_small_upper_inset(recovered,main_observations,duration,reference_background_stability(role_samples or [],recovered))):
        plan=[replace(sc,main_first=True) if sc.camera and same_camera(sc.camera,recovered)
              and sc.mode in ('reaction','group','reaction_large','content') else sc for sc in plan]
    # Stable full-screen studio conversation: keep the subject even when the
    # face is hidden, and do not switch to letterboxed landscape.
    if not recovered and preference in ('auto','layout_solo') and not any(sc.camera for sc in plan):
        focus,coverage,single_studio=full_track if full_track is not None else track_subject(source,start,duration,cancel_event=cancel_event)
        if focus and coverage>=.12:
            # A dense face track supplies the continuity missing in sparse scene samples.
            if single_studio or (preference=='layout_solo' and not any(sc.camera for sc in plan)):
                return [Scene(0,duration,'solo',focus=focus,preserve=not single_studio or bool(veto))]
        if focus and coverage>=.12:
            # A moving IRL background is not a reason to discard a verified
            # subject track. Preserve it even when the mode remains content.
            plan=[replace(sc,focus=tuple((max(0,t-sc.start),x) for t,x in focus if sc.start<=t<=sc.end))
                  if not sc.camera else sc for sc in plan]
    plan=[replace(sc,preserve=True) if ((not sc.camera and sc.mode=='content')
          or (room_refs and not sc.main_first and sc.mode=='reaction'
              and sc.camera and same_camera(sc.camera,recovered))) else sc for sc in plan]
    # For verified webcam panels, follow its participant within the actual inset.
    # Sparse samples already include its face positions, so no extra decode.
    return plan

def _inside_region(box,region):
    x,y,w,h=box;u,v,r,s=region
    return x>=u and y>=v and x+w<=u+r+.001 and y+h<=v+s+.001

def editorial_plan(plan,context,duration):
    """Apply bounded advice only to an already validated subject/layout.
    Never change webcam identity, audio, timeline or layout vocabulary.
    """
    from dataclasses import replace
    advice=validate_context(context,duration)
    candidates=[]
    for hint in advice:
        effect=hint.get('effect','none')
        if effect=='none':continue
        for i,scene in enumerate(plan):
            a=max(scene.start,hint['start']);b=min(scene.end,hint['end'])
            if b-a<3.5 or scene.mode not in ('solo','reaction','reaction_large'):continue
            if scene.mode=='solo':
                if not (scene.focus or scene.camera):continue
                if hint['mode']!='solo' or (scene.camera and not hint['camera']):continue
            elif not (scene.camera and hint['camera'] and same_camera(scene.camera,hint['camera'])):continue
            if scene.camera and hint['camera'] and not same_camera(scene.camera,hint['camera']):continue
            detail=tuple(hint.get('detail',[]))
            if effect=='object':
                # Only objects actually shown in the streamer's camera; never
                # zoom a face/object belonging to the reacted media.
                if scene.mode!='solo' or not detail or not _inside_region(detail,scene.camera or (0,0,1,1)):continue
            if effect in ('closeup','monochrome') and not (scene.focus or scene.tracks or scene.camera):continue
            if effect=='closeup' and not scene.focus and not scene.tracks:continue
            # A brief editorial accent, not a permanent filter. Frame-aligned cuts.
            a=round(a*24)/24;b=min(scene.end,round(min(b,a+ (8 if effect=='object' else 5))*24)/24)
            if a-scene.start<.15:a=scene.start
            if scene.end-b<.15:b=scene.end
            if b-a>=3.5:candidates.append((i,a,b,effect,detail))
    selected=[];last=-100.
    for item in sorted(candidates,key=lambda z:z[1]):
        if len(selected)==3:break
        if item[1]-last<6:continue
        selected.append(item);last=item[2]
    def slice_scene(s,a,b,effect='none',detail=()):
        # Preserve interpolation at the new boundary rather than jumping back
        # to the middle or reusing old relative timestamps.
        def clipped(points):
            if not points:return ()
            def at(t):
                if t<=points[0][0]:return points[0][1]
                for (t0,v0),(t1,v1) in zip(points,points[1:]):
                    if t<=t1:
                        q=(t-t0)/max(.001,t1-t0)
                        if isinstance(v0,(tuple,list)):return tuple(x+(y-x)*q for x,y in zip(v0,v1))
                        return v0+(v1-v0)*q
                return points[-1][1]
            lo=a-s.start;hi=b-s.start
            return ((0.,at(lo)),)+tuple((t-lo,v) for t,v in points if lo<t<hi)+((hi-lo,at(hi)),)
        return replace(s,start=a,end=b,tracks=clipped(s.tracks),focus=clipped(s.focus),effect=effect,detail=detail)
    output=[]
    for i,s in enumerate(plan):
        edits=[z for z in selected if z[0]==i]
        if not edits:output.append(s);continue
        cursor=s.start
        for _,a,b,effect,detail in edits:
            if a>cursor:output.append(slice_scene(s,cursor,a))
            output.append(slice_scene(s,a,b,effect,detail));cursor=b
        if cursor<s.end:output.append(slice_scene(s,cursor,s.end))
    return output

def analyze(source,start,duration,cameras=(),lines=(),preference='auto',cancel_event=None,audio_path=None,context=None,composition_samples=None):
    if normalize_preference(preference)=='layout_full_safe':
        if cancel_event is not None and cancel_event.is_set():raise InterruptedError('Enquadramento cancelado')
        return [Scene(0,duration,'content',preserve=True)]
    if normalize_preference(preference)=='auto' and not validate_context(context,duration):
        from .scoreboard_camera import detect
        camera=detect(source,start,duration,cancel_event)
        if camera:
            return [Scene(0,duration,'content',camera=camera,preserve=True)]
        # Tiny legacy proposals can be a chat badge rather than an actual
        # camera. Recheck the native lateral source before a solo-track
        # early return has a chance to crop away independent gameplay.
        if cameras and all(len(c)>=7 and c[5]*c[6]<=.035 for c in cameras):
            from .middle_edge_webcam import recover_source
            import sys
            middle=recover_source(sys.modules[__name__],source,start,duration,cancel_event,composition_samples)
            if middle:return middle
    plan=_analyze_base(source,start,duration,cameras,lines,preference,cancel_event,audio_path,context,composition_samples)
    if normalize_preference(preference)!='auto':return plan
    if (not validate_context(context,duration) and plan
            and all(sc.mode in ('solo','content') and not sc.camera for sc in plan)):
        import sys
        from . import lower_seams
        lower=lower_seams.recover(sys.modules[__name__],source,start,duration,plan,cancel_event)
        if lower:return editorial_plan(lower,context,duration)
    if not validate_context(context,duration) and len(plan)==1 and plan[0].camera:
        import sys
        from . import lower_seams
        safe=lower_seams.reject_false_lower_panel(sys.modules[__name__],source,start,duration,plan,cancel_event)
        if safe:return editorial_plan(safe,context,duration)
    if not validate_context(context,duration):
        import sys
        from . import upper_switch
        if (plan and any(sc.mode in ('content','solo') and not sc.camera and sc.end-sc.start>=2.5 for sc in plan)
                and all(not sc.main_first and sc.mode in ('content','solo','reaction','reaction_large') for sc in plan)):
            switched=upper_switch.recover(sys.modules[__name__],source,start,duration,cameras,cancel_event)
            if switched:return editorial_plan(switched,context,duration)
        from .framing_ai import correct_obvious_role_conflict
        corrected=correct_obvious_role_conflict(sys.modules[__name__],source,start,duration,plan,cameras,cancel_event)
        if corrected:return editorial_plan(corrected,context,duration)
    if (plan and any(s.mode=='content' and not s.camera and s.end-s.start>=5.5 for s in plan)
            and all(s.mode in ('content','reaction','reaction_large') and not s.main_first for s in plan)):
        from . import fixed_facecam,moving_webcam
        import sys
        module=sys.modules[__name__]
        recovered=None
        old_cameras=[s for s in plan if s.camera]
        if len(old_cameras)<=5 and sum(s.end-s.start for s in plan if not s.camera)>=5.5:
            fixed=fixed_facecam.recover(module,source,start,duration,cameras,cancel_event)
            if fixed and old_cameras:
                stable=next((s for s in fixed if s.camera),None)
                if stable and all(stable.start<=s.start+.12 and stable.end>=s.end-.12 for s in old_cameras):
                    conflicts=[s for s in old_cameras if not same_camera(s.camera,stable.camera)]
                    if len(conflicts)<=1 and all(fixed_facecam.verify_conflict(
                            module,source,start,s,stable.camera,cancel_event) for s in conflicts):
                        return editorial_plan(fixed,context,duration)
            elif fixed:
                recovered=fixed
        recovered=recovered or moving_webcam.recover(module,source,start,duration,cameras,cancel_event)
        if recovered:
            def overlap(a,b):return max(0.,min(a.end,b.end)-max(a.start,b.start))
            old=sum(s.end-s.start for s in plan if s.camera)
            unchanged=sum(overlap(a,b) for a in plan for b in recovered
                          if a.camera and b.camera and same_camera(a.camera,b.camera))
            gained=sum(overlap(a,b) for a in plan for b in recovered if not a.camera and b.camera)
            # Fix an unframed stretch without overriding a trusted camera,
            # studio shot, or a deliberate multi-person layout.
            if gained>=4.0 and unchanged>=old*.82:plan=recovered
    return editorial_plan(plan,context,duration)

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

def _tracked_fill(w,h,tw,th,focus=(),region=()):
    from .layout_v3 import crop_position_expression
    x,y,bw,bh=region or (0.,0.,1.,1.)
    x0=max(0,int(x*w)//2*2);y0=max(0,int(y*h)//2*2)
    x1=min(w//2*2,max(x0+2,_even((x+bw)*w)));y1=min(h//2*2,max(y0+2,_even((y+bh)*h)))
    aw,ah=x1-x0,y1-y0;cw=min(aw,_even(ah*tw/th));ch=min(ah,_even(aw*th/tw))
    def px(cx):return max(x0,min(x1-cw,int(cx*w-cw/2)//2*2))
    points=[]
    for t,cx in sorted(focus):
        if not (math.isfinite(t) and math.isfinite(cx)):continue
        t=max(0,float(t)); target=px(cx)
        if points:
            pt,last=points[-1]
            if t<=pt:continue
            limit=max(2,int(w*(.42 if abs(target-last)>cw*.22 else .22)*(t-pt))//2*2)
            if abs(target-last)<max(2,w*.012):target=last
            else:target=max(last-limit,min(last+limit,target))
        points.append((t,target))
    if points and points[0][0]>0:points.insert(0,(0,points[0][1]))
    expr=crop_position_expression(points) if points else str(px(x+bw/2))
    return f"crop={cw}:{ch}:'{expr}':{y0+(ah-ch)//4*2},"+_fill(tw,th)

def _editorial_filter(scene,tw,th):
    if scene.effect=='monochrome':return ',hue=s=0'
    if scene.effect=='closeup' and scene.camera and not near_camera(scene) and not any(f[3]>.42 for f in scene.faces):
        return f",zoompan=z='1+0.10*min(1,on/24)*min(1,max(0,({(scene.end-scene.start)*24:.3f}-on)/24))':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d=1:s={tw}x{th}:fps=24,setsar=1"
    return ''

def _object_region(scene,w,h,tw,th):
    if scene.effect!='object' or not scene.detail:return ()
    x,y,bw,bh=scene.detail;region=scene.camera or (0,0,1,1)
    if not _inside_region(scene.detail,region):return ()
    # Include the entire object and breathing room; decline if the available
    # camera region cannot fit the object at the output aspect.
    u,v,r,s=region;rw=max(bw*1.18,bh*1.18*h/w*tw/th);rh=rw*w/h*th/tw
    if rw>r or rh>s:return ()
    return max(u,min(u+r-rw,x+bw/2-rw/2)),max(v,min(v+s-rh,y+bh/2-rh/2)),rw,rh

def near_camera(scene):
    if not scene.camera:return False
    _,_,w,h=scene.camera
    faces=[f for f in scene.faces if _inside(f,scene.camera)]
    faces.extend(f for _,f in scene.tracks if _inside(f,scene.camera))
    return any(f[2]>=w*.40 or f[3]>=h*.55 for f in faces)

def natural_camera_panel(scene,w,h,tw,th):
    return _crop(scene.camera,w,h)+','+_fit(tw,th)

def refine_camera_seams(rect,frames):
    """Snap an already verified webcam to corroborated, localized source seams.
    Never create a camera or infer an unobserved edge from a face. A screen
    boundary is retained when no separate physical edge is measured.
    """
    import numpy as np
    if len(rect)!=4 or not all(math.isfinite(v) for v in rect):return rect
    x,y,w,h=rect
    if not (.07<=w<=.55 and .07<=h<=.60 and w*h<=.30):return rect
    images=[q for q in frames if q is not None and getattr(q,'ndim',0)==2]
    if len(images)<3:return rect
    # Bounded temporal consensus; images may be from widely separated shots.
    images=[images[i] for i in np.unique(np.round(np.linspace(0,len(images)-1,min(9,len(images)))).astype(int))]
    H,W=images[0].shape
    if W<300 or H<160 or any(q.shape!=(H,W) for q in images):return rect
    a=np.stack(images).astype('float32')
    l,t,r,b=x*W,y*H,(x+w)*W,(y+h)*H
    orig=(l,t,r,b);result=list(orig);proven=[]
    for edge,old in enumerate(orig):
        vert=edge in (0,2);axis=2 if vert else 1;size=W if vert else H
        # Use the central 70% of the proposed perpendicular edge, excluding
        # rounded corners and most border/overlay intersections.
        if vert:
            lo=max(0,round(t+(b-t)*.15));hi=min(H,round(b-(b-t)*.15))
            if hi-lo<14:continue
            q=np.abs(np.diff(a[:,lo:hi,:],axis=2))
        else:
            lo=max(0,round(l+(r-l)*.15));hi=min(W,round(r-(r-l)*.15))
            if hi-lo<14:continue
            q=np.abs(np.diff(a[:,:,lo:hi],axis=1)).transpose(0,2,1)
        radius=max(4,round(size*(.035 if vert else .045)))
        low=max(1,int(round(old))-radius);high=min(size-1,int(round(old))+radius)
        if high-low<3:continue
        z=q[:,:,low-1:high]
        means=z.mean(1);coverage=(z>=10).mean(1)
        base=np.median(means,axis=1)
        votes=(means>=14.) & (coverage>=.58) & (means>=1.65*np.maximum(1.,base[:,None]))
        count=votes.sum(0);strength=np.median(means,axis=0)
        # A strong separating edge must recur at a common source coordinate.
        k=int(np.argmax(np.where(count>=max(3,math.ceil(len(images)*.60)),strength,-1.)))
        if count[k]<max(3,math.ceil(len(images)*.60)):continue
        alternatives=[strength[i] for i in range(len(strength)) if abs(i-k)>2 and count[i]>=max(3,math.ceil(len(images)*.60))]
        if alternatives and strength[k]<1.12*max(alternatives):continue
        # A 320px review must not round away already measured 640px bounds.
        new=float(low+k)
        if W<500 and abs(new-old)<=1.15:new=old
        result[edge]=new;proven.append(edge)
    # Need independent perpendicular evidence before adjusting any edge.
    if not any(i in proven for i in (0,2)) or not any(i in proven for i in (1,3)):return rect
    ll,tt,rr,bb=result
    if not (0<=ll<rr<=W and 0<=tt<bb<=H):return rect
    nw,nh=(rr-ll)/W,(bb-tt)/H
    if not (.72<=nw/w<=1.30 and .72<=nh/h<=1.30 and .65<=nw*nh/(w*h)<=1.45):return rect
    return (ll/W,tt/H,nw,nh)

def _camera_edge_proven(gray,rect,edge,*,soft=False):
    """A measured straight source seam is not a crop error; no pixels beyond it."""
    if gray is None:return None
    import numpy as np
    if getattr(gray,'ndim',0)!=2:return None
    H,W=gray.shape;x,y,w,h=rect
    a=gray.astype('float32',copy=False)
    if edge in (0,2):
        k=round((x if edge==0 else x+w)*W)-1
        l=max(0,round((y+h*.12)*H));r=min(H,round((y+h*.88)*H))
        q=np.abs(np.diff(a[l:r,:],axis=1)).T
    else:
        k=round((y if edge==1 else y+h)*H)-1
        l=max(0,round((x+w*.12)*W));r=min(W,round((x+w*.88)*W))
        q=np.abs(np.diff(a[:,l:r],axis=0))
    if k<2 or k>=len(q)-2 or q.shape[1]<12:return None
    means=q.mean(axis=1);near=means[max(0,k-10):k+11]
    if len(near)<5:return None
    i=k-2+int(np.argmax(means[k-2:k+3]))
    if soft:
        # Only corroborates an already strongly established corner seam.
        # Never sufficient by itself to discover an inset.
        return bool(means[i]>=12 and (q[i]>=12).mean()>=.35 and means[i]>=1.8*max(1.,float(np.median(near))))
    return bool(means[i]>=16 and (q[i]>=12).mean()>=.62 and means[i]>=2.0*max(1.,float(np.median(near))))

def avoid_empty_camera(plan,samples):
    """Use the complete main source when a confirmed inset is inactive.
    Face absence alone is insufficient: require repeated stable inset pixels,
    either independent local absence or meaningful outside activity, and time-separated observations. Keep the
    original image, including any inset, rather than invent missing pixels.
    """
    import numpy as np
    import cv2
    detector=None
    try:
        from .framing_ai import MODEL
        if MODEL.is_file():detector=cv2.FaceDetectorYN.create(str(MODEL),'',(640,360),.65,.3,40)
    except Exception:pass
    out=[]
    for sc in plan:
        if not sc.camera or sc.main_first or sc.effect!='none' or sc.mode not in ('reaction','reaction_large','content') or sc.end-sc.start<8:
            out.append(sc);continue
        x,y,w,h=sc.camera
        relevant=sorted(((t,fs,g) for t,fs,g in samples if sc.start<=t<sc.end and g is not None and getattr(g,"ndim",0)==2),key=lambda r:r[0])
        if len(relevant)<3 or w<=0 or h<=0:
            out.append(sc);continue
        occupancy={}
        def occupied(row):
            t,fs,g=row
            if t in occupancy:return occupancy[t]
            if any(len(f)>=4 and _inside(f[:4],sc.camera) for f in fs):
                occupancy[t]=True;return True
            if detector is None:return None
            try:
                hh,ww=g.shape
                roi=g[max(0,round(y*hh)):min(hh,round((y+h)*hh)),max(0,round(x*ww)):min(ww,round((x+w)*ww))]
                if min(roi.shape)<18:return None
                _,hits=detector.detect(cv2.cvtColor(cv2.resize(roi,(640,360)),cv2.COLOR_GRAY2BGR))
                value=bool(hits is not None and any(f[-1]>=.65 and 0<=f[0]+f[2]/2<=640 and 0<=f[1]+f[3]/2<=360 and f[2]>=25 and f[3]>=35 for f in hits))
                occupancy[t]=value;return value
            except Exception:return None
        def clean(row):
            return occupied(row) is not True
        def evidence(a,b):
            t,fs,g=a;u,gs,j=b
            if not 1.0<=u-t<=9.0 or g.shape!=j.shape or not clean(a) or not clean(b):return False
            hh,ww=g.shape
            l=max(0,round((x+w*.08)*ww));r=min(ww,round((x+w*.92)*ww))
            top=max(0,round((y+h*.08)*hh));bottom=min(hh,round((y+h*.92)*hh))
            if r-l<12 or bottom-top<12:return False
            delta=np.abs(g.astype('float32')-j.astype('float32'))
            inside=delta[top:bottom,l:r]
            if float(inside.mean())>3.6 or float((inside>18).mean())>.035:return False
            outside=np.ones(g.shape,dtype=bool)
            outside[max(0,int(y*hh)-3):min(hh,math.ceil((y+h)*hh)+3),max(0,int(x*ww)-3):min(ww,math.ceil((x+w)*ww)+3)]=False
            if not outside.any():return False
            main=float(delta[outside].mean())
            has_main=lambda faces:any(len(f)>=4 and f[2]>=.025 and f[3]>=.045 and not _inside(f[:4],sc.camera) for f in faces)
            # A parked external view may be perfectly still as well. The
            # local enlarged detector's repeated absence plus stable actual
            # inset pixels is sufficient to avoid highlighting empty seats.
            # If face detection is unavailable, retain the older motion gate.
            return main>=6.0 or (has_main(fs) and has_main(gs) and main>=2.5) or (occupied(a) is False and occupied(b) is False)
        edges=[evidence(a,b) for a,b in zip(relevant,relevant[1:])]
        intervals=[];i=0
        while i<len(edges):
            if not edges[i]:i+=1;continue
            j=i+1
            while j<len(edges) and edges[j]:j+=1
            t,u=relevant[i][0],relevant[j][0]
            if j-i>=2 and u-t>=8.:
                a=sc.start if i==0 and t-sc.start<=9. else (t+relevant[i-1][0])/2 if i else t
                b=sc.end if j==len(relevant)-1 and sc.end-u<=9. else (u+relevant[j+1][0])/2 if j+1<len(relevant) else u
                a=max(sc.start,round(a*24)/24);b=min(sc.end,round(b*24)/24)
                if b-a>=8:intervals.append((a,b))
            i=j
        if not intervals:out.append(sc);continue
        cursor=sc.start
        for a,b in intervals:
            if a>cursor+1e-5:out.append(_retry_slice(sc,cursor,a))
            # A known main crop was already checked against the subject
            # envelope. Without one use the whole source, never a guessed crop.
            out.append(Scene(a,b,'content',preserve=True,main_crop=sc.main_crop))
            cursor=b
        if sc.end>cursor+1e-5:out.append(_retry_slice(sc,cursor,sc.end))
    return out

def _dark_corner_bounds(rect,rows,inset_face):
    """Measured dim lower-corner inset: require two recurrent seams, one
    strongly lit and the other spatially distinct even when nearly black.
    A fixed top line / a face alone never authorizes a second panel.
    """
    import numpy as np
    x,y,w,h=rect
    if not (len(rows)>=4 and rows[-1][0]-rows[0][0]>=2 and y+h>=.975 and .15<=w<=.45 and .25<=h<=.46 and (x<=.025 or x+w>=.975)):return None
    right=x>.5
    rows=[rows[i] for i in np.unique(np.round(np.linspace(0,len(rows)-1,min(9,len(rows)))).astype(int))]
    measured=[]
    for t,fs,gray in rows:
        H,W=gray.shape
        if W<500 or H<280:continue
        a=(gray[:,::-1] if right else gray).astype('float32')
        edge=round(w*W);top=round(y*H)
        # Search locally around the proposed camera, not all image edges.
        l=max(8,round(edge*.12));r=min(W-1,round(edge*.88))
        q=np.abs(np.diff(a[:,l:r],axis=0));v=q.mean(1)
        lo=max(1,top-17);hi=min(H-2,top+17)
        if hi<=lo:continue
        j=lo+int(np.argmax(v[lo:hi]))
        if v[j]<25 or float((q[j]>=12).mean())<.65 or v[j]<2*max(1.,float(np.median(v[lo:hi]))):continue
        t0=j+1;vt0=round(t0+(H-t0)*.12);vt1=round(H-(H-t0)*.12)
        q=np.abs(np.diff(a[vt0:vt1,:],axis=1)).T;v=q.mean(1)
        lo=max(1,edge-14);hi=min(W-2,edge+14)
        if hi<=lo:continue
        k=lo+int(np.argmax(v[lo:hi]));e=k+1
        if v[k]<3.5 or float((q[k]>=6).mean())<.15 or v[k]<4*max(.5,float(np.median(v[lo:hi]))):continue
        box=(1-e/W if right else 0.,t0/H,e/W,1-t0/H)
        roi=a[t0+3:H-3,3:e-3]
        if min(roi.shape)<18 or float(roi.mean())>28 or float(roi.std())<10:continue
        # A real, visible person in this exact dark inset is mandatory.
        measured.append((t,t0,e,box,inset_face(gray,box,.80)))
    if len(measured)<max(4,math.ceil(len(rows)*.75)):return None
    top=int(round(float(np.median([z[1] for z in measured]))));edge=int(round(float(np.median([z[2] for z in measured]))))
    consistent=[z for z in measured if abs(z[1]-top)<=2 and abs(z[2]-edge)<=2]
    if len(consistent)<max(4,math.ceil(len(rows)*.75)) or sum(z[4] for z in consistent)<3:return None
    H,W=rows[0][2].shape
    return (1-edge/W if right else 0.,top/H,edge/W,1-top/H)

def validate_camera_panels(plan,samples):
    """Fail closed: a face in the scene is not a separate camera.
    Require an actually bounded inset over repeated original source frames.
    An unverified rectangle must never create a second portrait panel.
    """
    import cv2
    detector=None
    def inset_face(gray,box,confidence=.65):
        nonlocal detector
        try:
            from .framing_ai import MODEL
            if not MODEL.is_file():return False
            if detector is None:detector=cv2.FaceDetectorYN.create(str(MODEL),'',(640,360),.65,.3,40)
            hh,ww=gray.shape;a,b,c,d=box
            roi=gray[max(0,round(b*hh)):min(hh,round((b+d)*hh)),max(0,round(a*ww)):min(ww,round((a+c)*ww))]
            if min(roi.shape)<18:return False
            _,hits=detector.detect(cv2.cvtColor(cv2.resize(roi,(640,360)),cv2.COLOR_GRAY2BGR))
            # Native camera may already cut a forehead or cheek at its
            # own edge. Retain only faces mostly inside that proven inset;
            # do not expand to pixels from the independent main scene.
            def visible(f):
                x,y,w,h=map(float,f[:4])
                if not (f[-1]>=confidence and .045<=w/640<=.88 and .12<=h/360<=1.10):return False
                if not (0<=x+w/2<=640 and 0<=y+h/2<=360):return False
                return max(0,min(640,x+w)-max(0,x))*max(0,min(360,y+h)-max(0,y))>=.75*w*h
            return hits is not None and any(visible(f) for f in hits)
        except Exception:return False
    out=[]
    for index,sc in enumerate(plan):
        if sc.content_panels:
            out.append(sc);continue
        if not sc.camera:
            # A short loss of the same dim corner camera is recoverable
            # only from independently measured pixels in this exact span.
            # No propagation of earlier face/edge votes into a new scene.
            if sc.mode=='content' and sc.preserve and not sc.main_first and sc.effect=='none' and sc.end-sc.start>=5:
                rows=sorted((t,fs,g) for t,fs,g in samples if sc.start<=t<sc.end and g is not None and getattr(g,'ndim',0)==2)
                neighbors=[plan[j].camera for j in (index-1,index+1) if 0<=j<len(plan) and plan[j].camera]
                proofs=[_dark_corner_bounds(box,rows,inset_face) for box in neighbors]
                valid=[q for q in proofs if q]
                if valid and all(same_camera(valid[0],q) for q in valid):
                    out.append(Scene(sc.start,sc.end,'reaction',camera=valid[0],preserve=True,native_camera=True));continue
            out.append(sc);continue
        x,y,w,h=sc.camera
        edges=(x>.025,y>.025,x+w<.975,y+h<.975)
        sides=[i for i,z in enumerate(edges) if z]
        valid_geometry=(all(math.isfinite(v) for v in sc.camera) and .08<=w<=.85 and .08<=h<=.85
                        and 0<=x<x+w<=1.001 and 0<=y<y+h<=1.001
                        and any(i%2==0 for i in sides) and any(i%2==1 for i in sides))
        rows=sorted((t,fs,g) for t,fs,g in samples if sc.start<=t<sc.end and g is not None and getattr(g,'ndim',0)==2)
        proof=[];faces=0;soft_proof=[]
        # Lower, rounded IRL camera edges can nearly disappear when the
        # independent view passes across similar colors. Admit a soft seam
        # ONLY after repeated strong rectangular and facial proof in this
        # same scene. Both perpendicular exposed sides must remain visible.
        soft_corner=(valid_geometry and len(sides)==2 and 1 in sides and
                     (0 in sides or 2 in sides) and y+h>=.975 and
                     .15<=w<=.45 and .18<=h<=.45 and w*h<=.20)
        if valid_geometry:
            for t,fs,g in rows:
                # All exposed edges must support the proposed rectangle, not
                # only a piece of wall, tabletop, or one unrelated straight line.
                found=[_camera_edge_proven(g,sc.camera,i) is True for i in sides]
                if all(found):
                    proof.append(t)
                    faces+=int(any(len(f)>=4 and _inside(f[:4],sc.camera) for f in fs) or (faces<2 and inset_face(g,sc.camera)))
                if soft_corner and (all(found) or all(_camera_edge_proven(g,sc.camera,i,soft=True) is True for i in sides)):
                    soft_proof.append(t)
        # Each scene needs its own samples. A camera verified in an earlier
        # shot cannot authorize a duplicate in a later full-screen shot.
        strict=(valid_geometry and len(rows)>=3 and len(proof)>=max(3,math.ceil(len(rows)*.65))
                and proof[-1]-proof[0]>=2. and faces>=2)
        corroborated=(soft_corner and len(rows)>=3 and len(proof)>=max(2,math.ceil(len(rows)*.50))
                      and len(soft_proof)==len(rows) and proof[-1]-proof[0]>=2. and faces>=2)
        # A real native corner may have a less distinct perpendicular seam
        # against a similarly colored scene. Require measured repeated paired
        # edges and high-confidence inset faces, never merely a face.
        paired=False
        if valid_geometry and not (strict or corroborated):
            from .corner_recovery import prove
            paired=prove(sc.camera,rows,_camera_edge_proven,inset_face)
        if not (strict or corroborated or paired) and valid_geometry:
            from .middle_edge_webcam import prove_known
            paired=prove_known(sc.camera,[g for t,fs,g in rows])
        if strict or corroborated or paired:
            out.append(sc)
        else:
            dark=_dark_corner_bounds(sc.camera,rows,inset_face) if valid_geometry else None
            if dark:
                from dataclasses import replace
                out.append(replace(sc,camera=dark,native_camera=True))
            else:out.append(Scene(sc.start,sc.end,'content',preserve=True))
    return out

def supplement_camera_samples(source,start,plan,samples,cancel_event=None):
    """Collect missing local evidence for short proposed camera shots.
    No reuse across camera changes and no new candidate rectangles.
    """
    import cv2
    rows=list(samples);targets=[]
    for index,sc in enumerate(plan):
        adjacent=(sc.mode=='content' and sc.preserve and sc.effect=='none' and not sc.main_first and sc.end-sc.start>=5 and any(0<=j<len(plan) and plan[j].camera for j in (index-1,index+1)))
        if (not sc.camera and not adjacent) or sc.end-sc.start<2.5:continue
        local=[t for t,fs,g in rows if sc.start<=t<sc.end and g is not None]
        if len(local)>=4:continue
        for frac in (.12,.36,.64,.88):
            t=sc.start+(sc.end-sc.start)*frac
            if all(abs(t-u)>=.25 for u in local):
                targets.append(t);local.append(t)
    if not targets:return rows
    cap=cv2.VideoCapture(str(source))
    try:
        for t in sorted(set(targets))[:48]:
            if cancel_event is not None and cancel_event.is_set():raise InterruptedError()
            cap.set(cv2.CAP_PROP_POS_MSEC,(start+t)*1000)
            ok,frame=cap.read()
            if not ok:continue
            # Check the decoded time when supplied by the backend.
            pos=cap.get(cv2.CAP_PROP_POS_MSEC)/1000
            if pos>0 and abs(pos-start-t)>.5:continue
            h,w=frame.shape[:2];scale=min(1.,640/w)
            gray=cv2.cvtColor(cv2.resize(frame,(max(2,round(w*scale)),max(2,round(h*scale))),interpolation=cv2.INTER_AREA),cv2.COLOR_BGR2GRAY)
            rows.append((t,(),gray))
    finally:cap.release()
    return sorted(rows,key=lambda row:row[0])

def protect_camera_pixels(plan,samples):
    """Automatic-only: do not lose native webcam pixels or hide its duplicate.
    Expand a measured face only when the same crop edge is crossed repeatedly.
    Do not guess missing face pixels or select a person outside this camera.
    """
    from dataclasses import replace
    plan=avoid_empty_camera(plan,samples)
    out=[]
    for sc in plan:
        if not sc.camera:
            out.append(sc);continue
        from .middle_edge_webcam import prove_known
        frames=[gray for t,fs,gray in samples if sc.start<=t<sc.end]
        if prove_known(sc.camera,frames):
            # These three measured sides already define a camera, not chat.
            # Keep the exact native pixels instead of snapping to nearby text.
            out.append(replace(sc,native_camera=True));continue
        measured=refine_camera_seams(sc.camera,frames)
        if measured!=sc.camera:sc=replace(sc,camera=measured)
        x,y,w,h=sc.camera
        if not all(math.isfinite(v) for v in sc.camera) or w<=0 or h<=0:
            out.append(sc);continue
        evidence=[[],[],[],[]];seams=set()
        for t,faces,gray in samples:
            if not sc.start<=t<sc.end:continue
            for f in faces:
                if len(f)!=4 or not all(math.isfinite(v) for v in f):continue
                a,b,fw,fh=f
                if fw<=0 or fh<=0:continue
                if not _inside(f,sc.camera):continue
                overlap=max(0,min(x+w,a+fw)-max(x,a))*max(0,min(y+h,b+fh)-max(y,b))
                if overlap<fw*fh*.62:continue
                # Real face bounds, with small padding only on a clipped edge.
                v=(max(0,a-fw*.05),max(0,b-fh*.05),min(1,a+fw*1.05),min(1,b+fh*1.05))
                for i,(q,old) in enumerate(zip(v,(x,y,x+w,y+h))):
                    if (i<2 and q<old-.008) or (i>=2 and q>old+.008):
                        seam=_camera_edge_proven(gray,sc.camera,i)
                        if seam:seams.add(i)
                        elif seam is False:evidence[i].append((t,q))
        bounds=[x,y,x+w,y+h]
        for i,rows in enumerate(evidence):
            if i in seams or len({round(t,2) for t,q in rows})<2:continue
            bounds[i]=(min if i<2 else max)(q for t,q in rows)
        l,u,r,b=bounds
        # Small expansion is enough to include a clipped visible face.
        # For ambiguous larger changes, keep the entire original camera instead.
        if (r-l<=w*1.36 and b-u<=h*1.36 and (r-l)*(b-u)<=w*h*1.45):
            rect=(l,u,r-l,b-u) if bounds!=[x,y,x+w,y+h] else sc.camera
        else:rect=sc.camera
        out.append(replace(sc,camera=rect,native_camera=True))
    return validate_camera_panels(out,samples)

def stabilize_native_duo(plan):
    """Keep a continuous proven native camera stable as face counts fluctuate.
    Never fuse a real camera move, missing-camera span or editorial change.
    Call only after source validation has accepted each member independently.
    """
    from dataclasses import replace
    def eligible(sc):
        return (sc.native_camera and len(sc.camera)==4 and sc.mode in ('group','reaction')
                and not sc.main_first and sc.effect=='none' and not sc.detail and not sc.content_panels)
    out=[];i=0
    while i<len(plan):
        first=plan[i];j=i+1
        if eligible(first):
            while j<len(plan):
                nxt=plan[j];prev=plan[j-1]
                if (not eligible(nxt) or nxt.camera!=first.camera or nxt.main_crop!=first.main_crop
                    or abs(prev.end-nxt.start)>1e-5):break
                j+=1
        run=plan[i:j]
        if len({x.mode for x in run})>1:
            out.append(replace(first,end=run[-1].end,mode='group',faces=(),tracks=(),focus=(),preserve=True))
        else:out.extend(run)
        i=j
    return out

def safe_upper_camera_crop(scene,w,h,tw,th):
    """Fill with a real crop only when the tracked face retains all margins."""
    if scene.native_camera or not scene.camera or scene.mode=='group' or len(scene.faces)>1:return ()
    x,y,bw,bh=scene.camera
    hits=[(t,f) for t,f in scene.tracks if _inside(f,scene.camera)]
    span=scene.end-scene.start
    if (len(hits)<3 or hits[0][0]>min(2.,span*.18) or
            hits[-1][0]<span-min(2.,span*.18)):
        return ()
    # A crop exceeding about a quarter of either dimension looks like a zoom.
    cw=min(bw,bh*h/w*tw/th)
    ch=min(bh,bw*w/h*th/tw)
    if cw<bw*.76 or ch<bh*.76:return ()
    left=min(f[0]-f[2]*.15 for _,f in hits)
    right=max(f[0]+f[2]*1.15 for _,f in hits)
    top=min(f[1]-f[3]*.24 for _,f in hits)
    bottom=max(f[1]+f[3]*1.19 for _,f in hits)
    # Pixel margin absorbs even alignment done by the encoder filter.
    slackx=4/w;slacky=4/h
    lo=max(x,right+slackx-cw);hi=min(x+bw-cw,left-slackx)
    up=max(y,bottom+slacky-ch);down=min(y+bh-ch,top-slacky)
    if lo>hi+1e-8 or up>down+1e-8:return ()
    return (min(hi,max(lo,x+(bw-cw)/2)),min(down,max(up,y+(bh-ch)/2)),cw,ch)


def add_upper_camera(g,source,out,tag,scene,w,h,tw,th):
    rect=safe_upper_camera_crop(scene,w,h,tw,th)
    effect=_editorial_filter(scene,tw,th) if scene.effect=='monochrome' else ''
    if rect:
        g.append(f'[{source}]'+_crop(rect,w,h)+','+_fill(tw,th)+effect+f'[{out}]')
        return
    crop=_crop(scene.camera,w,h)
    g.append(f'[{source}]'+crop+f',split=2[{tag}camera_bg][{tag}camera_fg]')
    g.append(f'[{tag}camera_bg]'+_fill(tw,th)+f',gblur=sigma=19,eq=brightness=-0.055:saturation=0.85[{tag}camera_fill]')
    g.append(f'[{tag}camera_fg]scale={tw}:{th}:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=fast_bilinear,setsar=1,format=yuv420p[{tag}camera_original]')
    g.append(f'[{tag}camera_fill][{tag}camera_original]overlay=(W-w)/2:(H-h)/2:shortest=1,setsar=1'+effect+f'[{out}]')


def band_position(scene):
    if scene.content_panels:return 440
    if scene.camera and scene.mode in ('reaction','group','reaction_large','content'):
        if scene.main_first or scene.mode=='content' or near_camera(scene) or scene.preserve or scene.camera[2]>=.38:return 440
        return {'reaction':778,'group':818,'reaction_large':818}[scene.mode]
    return HEIGHT-BAND

def reaction_layer_mask(scene,w,h):
    """Hide only the already isolated, corner webcam in the reaction feed."""
    if scene.native_camera or scene.mode not in ('reaction','reaction_large','group') or len(scene.camera)!=4:
        return ''
    x,y,bw,bh=scene.camera
    if (not all(math.isfinite(v) for v in scene.camera) or not 0<=x<x+bw<=1.001
            or not 0<=y<y+bh<=1.001 or bw>.43 or bh>.52
            or (x>.17 and x+bw<.83)):
        # Ambiguous or unusually large regions are left untouched.
        return ''
    x0=max(0,int(x*w)-2);y0=max(0,int(y*h)-2)
    x1=min(w,math.ceil((x+bw)*w)+2);y1=min(h,math.ceil((y+bh)*h)+2)
    return f'drawbox=x={x0}:y={y0}:w={x1-x0}:h={y1-y0}:color=0x101820:t=fill'


_PRESERVE_SUBJECT_HEIGHT=900


def graph(plan,w,h,subtitles=False,brand=True,*,moldura=False):
    g=[];n=len(plan);labels=[f's{i}' for i in range(n)]
    g.append('[0:v]fps=24,setpts=PTS-STARTPTS'+(f',split={n}'+''.join(f'[{x}]' for x in labels) if n>1 else '[s0]'))
    for i,s in enumerate(plan):
        p=f'd{i}_';src=p+'src';out=p+'out';upper=band_position(s)
        g.append(f'[{labels[i]}]trim=start={s.start:.6f}:end={s.end:.6f},setpts=PTS-STARTPTS[{src}]')
        if s.content_panels:
            # Two distinct, measured regions of one source: not a webcam.
            top,main=s.content_panels
            g.append(f'[{src}]split=2[{p}actor][{p}document]')
            g.append(f'[{p}actor]'+_crop(top,w,h)+','+_fit(720,upper)+f'[{p}top]')
            g.append(f'[{p}document]'+_crop(main,w,h)+','+_fit(720,HEIGHT-BAND-upper)+f'[{p}bottom]')
            g.append(f'[{p}top]pad=720:{upper+BAND}:0:0:color=0x0b1a2b[{p}band]')
            g.append(f'[{p}band][{p}bottom]vstack=inputs=2[{out}]')
            continue
        if upper<HEIGHT-BAND:
            g.append(f'[{src}]split=2[{p}cam][{p}game]')
            if s.main_first:
                # Preserve every original pixel in the upper panel. The
                # reacted insert remains a separate lower panel; its original
                # small copy in the upper image is intentionally not masked.
                add_upper_camera(g,p+'game',p+'top',p+'main_',Scene(s.start,s.end,'group',camera=(0,0,1,1)),w,h,720,upper)
                lower=HEIGHT-BAND-upper
                add_upper_camera(g,p+'cam',p+'bottom',p,s,w,h,720,lower)
                g.append(f'[{p}top]pad=720:{upper+BAND}:0:0:color=0x0b1a2b[{p}band]')
                g.append(f'[{p}band][{p}bottom]vstack=inputs=2[{out}]')
                continue
            add_upper_camera(g,p+'cam',p+'top',p,s,w,h,720,upper)
            g.append(f'[{p}top]pad=720:{upper+BAND}:0:0:color=0x0b1a2b[{p}band]')
            lower=HEIGHT-BAND-upper
            game=p+'game'
            mask=reaction_layer_mask(s,w,h)
            if mask:
                if s.main_crop:
                    # The known inset was already extracted to the top. Obscure
                    # its duplicate using ONLY its own pixels, not a black box
                    # or reconstruction of the missing background.
                    x,y,bw,bh=s.camera
                    x0=max(0,int(x*w)//2*2);y0=max(0,int(y*h)//2*2)
                    g.append(f'[{game}]split=2[{p}clean_base][{p}duplicate]')
                    g.append(f'[{p}duplicate]'+_crop(s.camera,w,h)+f',gblur=sigma=65:steps=3[{p}duplicate_blur]')
                    g.append(f'[{p}clean_base][{p}duplicate_blur]overlay={x0}:{y0}:shortest=1[{p}game_clean]')
                else:
                    g.append(f'[{game}]'+mask+f'[{p}game_clean]')
                game=p+'game_clean'
            if s.main_crop:
                g.append(f'[{game}]'+_crop(s.main_crop,w,h)+f'[{p}game_focused]')
                game=p+'game_focused'
            if s.mode=='content':
                # Keep the entire scene visible, including objects at the edges.
                g.append(f'[{game}]'+_fit(720,lower)+f'[{p}bottom]')
            elif upper==440:
                # A close source webcam must not be enlarged. Keep all gameplay
                # pixels and fill the spare panel area with subdued background.
                g.append(f'[{game}]split=2[{p}bg][{p}fg]')
                g.append(f'[{p}bg]'+_fill(720,lower)+f',gblur=sigma=24,eq=brightness=-0.18[{p}back]')
                g.append(f'[{p}fg]scale=720:{lower}:force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1[{p}front]')
                g.append(f'[{p}back][{p}front]overlay=(W-w)/2:(H-h)/2[{p}bottom]')
            else:
                g.append(f'[{game}]'+_fit(720,lower)+f'[{p}bottom]')
            g.append(f'[{p}band][{p}bottom]vstack=inputs=2[{out}]')
        else:
            # Even the error/fallback plan fills the portrait. No duplicated
            # picture, no small landscape strip in the middle of the screen.
            focus=s.focus or tuple((t,f[0]+f[2]/2) for t,f in s.tracks)
            if s.mode=='solo' and s.camera:
                filt=natural_camera_panel(s,w,h,720,HEIGHT-BAND)
            elif s.mode=='group' and not s.camera:
                # Keep group centroid rather than jumping between individual faces.
                center=sum(f[0]+f[2]/2 for f in s.faces)/len(s.faces) if s.faces else .5
                group_width=(max(f[0]+f[2] for f in s.faces)-min(f[0] for f in s.faces)) if s.faces else 0
                if group_width*w>h*720/(HEIGHT-BAND)*.88:
                    filt=_fit(720,HEIGHT-BAND)
                else:filt=_tracked_fill(w,h,720,HEIGHT-BAND,((0,center),))
            elif not s.camera and (s.preserve or s.effect=='object'):
                mid=_PRESERVE_SUBJECT_HEIGHT
                g.append(f'[{src}]split=2[{p}context][{p}subject]')
                g.append(f'[{p}context]'+_fill(720,HEIGHT-BAND)+f',gblur=sigma=30,eq=brightness=-0.22[{p}bg]')
                if s.preserve or (s.effect=='object' and s.detail) or not focus:
                    # Keep the full image for objects; never zoom into a guessed detail.
                    main=f'scale=720:{mid}:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=fast_bilinear,setsar=1,format=yuv420p'
                else:
                    main=_tracked_fill(w,h,720,mid,focus)
                if s.main_crop:
                    main=_crop(s.main_crop,w,h)+','+main
                g.append(f'[{p}subject]'+main+f'[{p}fg]')
                g.append(f'[{p}bg][{p}fg]overlay=0:(H-h)/2,pad=720:1280:0:0:color=0x0b1a2b[{out}]')
                continue
            else:
                if not focus and s.faces:
                    f=max(s.faces,key=lambda f:f[2]*f[3]);focus=((0,f[0]+f[2]/2),)
                filt=_tracked_fill(w,h,720,HEIGHT-BAND,focus)
            detail=_object_region(s,w,h,720,HEIGHT-BAND)
            if detail and s.camera:filt=_tracked_fill(w,h,720,HEIGHT-BAND,(),detail)
            g.append(f'[{src}]'+filt+_editorial_filter(s,720,HEIGHT-BAND)+f',pad=720:1280:0:0:color=0x0b1a2b[{out}]')
    outputs=''.join(f'[d{i}_out]' for i in range(n))
    g.append(outputs+(f'concat=n={n}:v=1:a=0[pre]' if n>1 else 'null[pre]'))
    label='pre'
    if brand and moldura:
        # Position the style's seam inside the actual vertical split band;
        # hide it beyond the frame for single/full-picture scenes.
        positions=[band_position(s) for s in plan]
        if any(y<HEIGHT-BAND for y in positions):
            seam=[y if y<HEIGHT-BAND else -48 for y in positions]
            expr=str(seam[-1])
            for scene,y in reversed(list(zip(plan[:-1],seam[:-1]))):
                expr=f'if(lt(t,{scene.end:.6f}),{y},{expr})'
            g.append('movie=moldura-seam.png,format=rgba[mseam]')
            g.append(f"[{label}][mseam]overlay=0:'{expr}':format=auto:eof_action=repeat[seamed]")
            label='seamed'
        g.append('movie=moldura-frame.png,format=rgba[mframe]')
        g.append(f'[{label}][mframe]overlay=0:0:format=auto:eof_action=repeat[framed]')
        g.append('[framed]ass=dynamic-labels.ass[branded]');label='branded'
    elif brand:
        expr=str(band_position(plan[-1]))
        for scene in reversed(plan[:-1]):expr=f'if(lt(t,{scene.end:.6f}),{band_position(scene)},{expr})'
        g.append('movie=dynamic-brand.png,format=rgba[brand]')
        g.append(f"[{label}][brand]overlay=0:'{expr}':format=auto:eof_action=repeat[marked]")
        g.append('[marked]ass=dynamic-labels.ass[branded]');label='branded'
    g.append(f'[{label}]'+('ass=subtitles.ass[out]' if subtitles else 'null[out]'))
    return ';'.join(g)

def _panel_scan(path,duration,width,height,start=0.):
    import numpy as np
    args=['ffmpeg','-v','error','-nostdin','-threads','2','-ss',str(start),'-i',str(path),
          '-t',str(duration),'-an','-vf',f'fps=4,scale={width}:{height}:flags=area,format=gray','-f','rawvideo','pipe:1']
    try:r=subprocess.run(args,capture_output=True,timeout=max(35,min(180,duration*.8)))
    except (OSError,subprocess.TimeoutExpired):return None
    n=len(r.stdout)//(width*height)
    if r.returncode or n<max(4,math.floor(duration*4)-1):return None
    return np.frombuffer(r.stdout[:n*width*height],np.uint8).reshape(n,height,width)


def _panel_dark(a):
    import numpy as np
    return bool(a.size and np.percentile(a,98)<24 and a.std()<7)


def _retry_slice(sc,a,b):
    from dataclasses import replace
    def clip(points):
        if not points:return ()
        def at(t):
            if t<=points[0][0]:return points[0][1]
            for (t0,v0),(t1,v1) in zip(points,points[1:]):
                if t<=t1:
                    q=(t-t0)/max(.001,t1-t0)
                    if isinstance(v0,(tuple,list)):return tuple(x+(y-x)*q for x,y in zip(v0,v1))
                    return v0+(v1-v0)*q
            return points[-1][1]
        lo=a-sc.start;hi=b-sc.start
        return ((0.,at(lo)),)+tuple((t-lo,v) for t,v in points if lo<t<hi)+((hi-lo,at(hi)),)
    return replace(sc,start=a,end=b,tracks=clip(sc.tracks),focus=clip(sc.focus),effect='none',detail=())


def _localized_panel_retry(plan,duration,staged,source,start,moldura):
    # A bounded diagnostic of the failed encode, not a weaker quality check.
    # When reliable evidence is missing the caller uses the old full-frame fallback.
    import numpy as np
    if not plan or duration<=0 or duration>900:return None
    if moldura:from .molduras import quality_pixels
    frames=_panel_scan(staged,duration,72,128)
    if frames is None:return None
    intervals=[]
    for index,sc in enumerate(plan):
        if not sc.camera or band_position(sc)>=HEIGHT-BAND:continue
        y=round(band_position(sc)/10);end=min(128,y+math.ceil(BAND/10)+1)
        runs=[None,None]
        lo=max(0,math.ceil(sc.start*4-1e-6));hi=min(len(frames),math.ceil(sc.end*4-1e-6))
        for i in range(lo,hi+1):
            panels=() if i==hi else ((quality_pixels(frames[i],0,0,end=max(0,y-1)),quality_pixels(frames[i],0,0,start=end)) if moldura else (frames[i][:max(0,y-1)],frames[i][end:124]))
            for j in range(2):
                dark=i<hi and _panel_dark(panels[j])
                if dark and runs[j] is None:runs[j]=i
                if not dark and runs[j] is not None:
                    if i-runs[j]>=20:
                        intervals.append((index,max(sc.start,runs[j]/4),min(sc.end,i/4),j))
                    runs[j]=None
    if not intervals or len(intervals)>8:return None
    src=_panel_scan(source,duration,160,90,start)
    if src is None:return None
    def camera_only(sc,a,b,j):
        # A genuine single-camera view can be enlarged only when the rest
        # of the ORIGINAL source (not merely the failed crop) is black.
        if j!=1 or sc.main_first or sc.mode not in ('reaction','reaction_large') or len(sc.camera)!=4:return False
        x,y,w,h=sc.camera
        if not (0<=x and 0<=y and .08<=w<=.43 and .08<=h<=.52 and x+w<=1.001 and y+h<=1.001 and (x<.17 or x+w>.83)):return False
        x0=max(0,math.floor(x*160));x1=min(160,math.ceil((x+w)*160))
        y0=max(0,math.floor(y*90));y1=min(90,math.ceil((y+h)*90))
        mask=np.ones((90,160),dtype=bool)
        mask[max(0,y0-1):min(90,y1+1),max(0,x0-1):min(160,x1+1)]=False
        part=src[max(0,math.ceil(a*4-1e-6)):min(len(src),math.ceil(b*4-1e-6))]
        if len(part)<20:return False
        return all(_panel_dark(f[mask]) and np.percentile(f[y0:y1,x0:x1],98)>40 and f[y0:y1,x0:x1].std()>10 for f in part)
    out=[]
    for index,sc in enumerate(plan):
        trouble=sorted((a,b,j) for k,a,b,j in intervals if k==index)
        if not trouble:out.append(sc);continue
        joined=[]
        for a,b,j in trouble:
            if joined and a<=joined[-1][1]+.001:
                aa,bb,jj=joined.pop()
                joined.append((aa,max(bb,b),j if j==jj else -1))
            else:joined.append((a,b,j))
        cursor=sc.start
        for a,b,j in joined:
            if a>cursor:out.append(_retry_slice(sc,cursor,a))
            if camera_only(sc,a,b,j):
                out.append(Scene(a,b,'solo',camera=sc.camera,preserve=True))
            else:out.append(Scene(a,b,'content',preserve=True))
            cursor=b
        if cursor<sc.end:out.append(_retry_slice(sc,cursor,sc.end))
    return out


def quality_retry_plan(plan,duration,issue,preference,*,automatic,staged=None,source=None,start=0.,moldura=False):
    """Keep valid framing outside a confirmed failed panel span."""
    from dataclasses import replace
    if automatic and preference=='auto' and issue=='BLACK_PANEL':
        if staged is not None and source is not None:
            localized=_localized_panel_retry(plan,duration,staged,source,start,moldura)
            if localized:return localized
        return [Scene(0,duration,'content',preserve=True)]
    return [replace(sc,effect='none',detail=()) for sc in plan]


def _preserved_foreground(source_size):
    # Same placement as the uncropped portrait graph. Exclude one QA cell
    # at the boundary so blurred padding and the frame edge are not sampled.
    if (not isinstance(source_size,(tuple,list)) or len(source_size)!=2
            or not all(type(v) is int and 2<=v<=16000 for v in source_size)):
        return None
    w,h=source_size
    scale=min(720/w,_PRESERVE_SUBJECT_HEIGHT/h)
    width=2*math.floor(w*scale/2);height=2*math.floor(h*scale/2)
    top=math.ceil((HEIGHT-BAND-height)/20)+1
    bottom=math.floor((HEIGHT-BAND+height)/20)-1
    right=math.floor(width/10)-1
    if bottom-top<6 or right<7:return None
    return top,bottom,right


_MAX_BLACK_FRAME_SAMPLES=30*4
_MIN_VISIBLE_FRAME_SAMPLES=3*4


def output_quality(path,plan,duration,*,moldura=False,compression_still_check=False,foreground_source=None):
    """Cheap full-timeline luma check. Does not claim semantic quality."""
    import numpy as np
    if moldura:from .molduras import quality_pixels
    args=['ffmpeg','-v','error','-nostdin','-threads','2','-i',str(path),'-an','-vf','fps=4,scale=72:128:flags=area,format=gray','-f','rawvideo','pipe:1']
    try:r=subprocess.run(args,capture_output=True,timeout=max(35,min(180,duration*.8)))
    except subprocess.TimeoutExpired:return 'QUALITY_SCAN_TIMEOUT'
    if r.returncode:return 'QUALITY_DECODE_ERROR'
    n=len(r.stdout)//(72*128)
    if n<max(4,math.floor(duration*4)-4):return 'QUALITY_TRUNCATED'
    frames=np.frombuffer(r.stdout[:n*72*128],np.uint8).reshape(n,128,72)
    # At 4 fps allow a short fade, game transition or briefly dark camera.
    # Keep rejecting sustained failure and clips that are mostly black.
    dark_run=dark_frames=0
    panel_runs=[0,0]
    frozen=0;previous=None;still_anchor=None
    roi=_preserved_foreground(foreground_source)
    for i,f in enumerate(frames):
        scene=next((s for s in plan if s.start<=i/4<s.end),plan[-1])
        y=round(band_position(scene)/10);end=min(128,y+math.ceil(BAND/10)+1)
        # Mask branding and subtitles in the bottom edge of each panel.
        view=(quality_pixels(f,max(0,y-1),end) if moldura else
              np.concatenate((f[:max(0,y-1)].ravel(),f[end:124].ravel())))
        if roi and scene.mode=='content' and scene.preserve and not scene.camera and not scene.content_panels:
            actual=_preserved_foreground((max(2,round(foreground_source[0]*scene.main_crop[2])),foreground_source[1])) if scene.main_crop else roi
            top,bottom,right=actual or roi
            view=f[top:bottom,1:right].ravel()
        dark=bool(view.size and np.percentile(view,98)<30 and view.std()<9)
        dark_run=dark_run+1 if dark else 0
        dark_frames+=int(dark)
        if dark_run>_MAX_BLACK_FRAME_SAMPLES:return 'BLACK_SCREEN'
        if dark:
            # A real blackout is not a frozen visible picture or a bad
            # single panel. Keep timeline and audio intact for short gaps.
            frozen=0;previous=None;still_anchor=None;panel_runs=[0,0]
            continue
        # Detect long exact repeated frames, not merely a quiet streamer.
        repeated=previous is not None and np.array_equal(view,previous)
        if compression_still_check and still_anchor is not None and view.shape==still_anchor.shape:
            # The safe software retry can introduce a one-luma-unit dithering
            # change even on a dead source. Compare to a fixed anchor rather
            # than adjacent frames so slow, cumulatively visible motion passes.
            delta=np.abs(view.astype('int16')-still_anchor)
            repeated=bool(delta.size and delta.max()<=1 and delta.mean()<=.12)
        if repeated:
            frozen+=1
        else:
            frozen=0
            if compression_still_check:still_anchor=view.astype('int16')
        previous=view.copy()
        if frozen>=48:return 'FROZEN_VIDEO'

        if (scene.camera or scene.content_panels) and y<118:
            if moldura:
                upper=quality_pixels(f,0,0,end=max(0,y-1))
                lower=quality_pixels(f,0,0,start=end)
            else:
                upper=f[:max(0,y-1)];lower=f[end:124]
            def dark_panel(a):
                return bool(a.size and np.percentile(a,98)<24 and a.std()<7)
            for j,panel in enumerate((upper,lower)):
                panel_runs[j]=panel_runs[j]+1 if dark_panel(panel) else 0
            if max(panel_runs)>=20:return 'BLACK_PANEL'
        else:panel_runs=[0,0]
    if dark_frames and n-dark_frames<min(n,_MIN_VISIBLE_FRAME_SAMPLES):return 'BLACK_SCREEN'
    if dark_frames>_MAX_BLACK_FRAME_SAMPLES and dark_frames*4>=n*3:return 'BLACK_SCREEN'
    return ''

def make_brand(assets,scratch,plan,name,title):
    """Reuse exact channel logo and existing platform icons; add YouTube play mark."""
    import cv2,numpy as np
    assets=Path(assets);scratch=Path(scratch)
    canvas=np.full((BAND,720,3),(43,26,11),dtype=np.uint8)
    def add(path,x,y,ww,hh):
        img=cv2.imread(str(path),cv2.IMREAD_UNCHANGED)
        if img is None:raise FileNotFoundError(path)
        ratio=min(ww/img.shape[1],hh/img.shape[0]);img=cv2.resize(img,(max(1,round(img.shape[1]*ratio)),max(1,round(img.shape[0]*ratio))),interpolation=cv2.INTER_AREA)
        iy=y+(hh-img.shape[0])//2;ix=x+(ww-img.shape[1])//2
        region=canvas[iy:iy+img.shape[0],ix:ix+img.shape[1]]
        if img.ndim==3 and img.shape[2]==4:
            alpha=img[:,:,3:4].astype(float)/255;region[:]=(region*(1-alpha)+img[:,:,:3]*alpha).astype(np.uint8)
        else:region[:]=img[:,:,:3]
    add(assets/'clipesdss_logo.png',616,8,80,80)
    for fn,x in [('Kick.com_icon_logo.png',18),('Twitch_icon_2012.png',60),('Tiktok_icon.png',102)]:
        add(assets/'platform'/fn,x,30,34,34)
    cv2.rectangle(canvas,(144,34),(174,59),(0,0,255),-1)
    cv2.ellipse(canvas,(144,46),(5,12),0,90,270,(0,0,255),-1)
    cv2.ellipse(canvas,(174,46),(5,12),0,-90,90,(0,0,255),-1)
    cv2.fillConvexPoly(canvas,np.array([[153,38],[153,55],[166,46]],dtype=np.int32),(255,255,255))
    if not cv2.imwrite(str(scratch/'dynamic-brand.png'),canvas):raise OSError('Marca não gravada')
    make_channel_labels(scratch,plan,name)


def make_channel_labels(scratch,plan,name):
    scratch=Path(scratch)
    def clean(s,n):return re.sub(r'[\\{}\r\n]+',' ',str(s or '')).strip()[:n]
    name=(clean(name,36) or 'Canal não identificado').upper()
    def stamp(t):return f'{int(t//3600)}:{int(t//60)%60:02d}:{t%60:05.2f}'
    ass='''[Script Info]
ScriptType: v4.00+
PlayResX: 720
PlayResY: 1280
WrapStyle: 2
[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Name,DejaVu Sans,34,&H00FFFFFF,&H00FFFFFF,&H005D239A,&H00000000,-1,-1,0,0,100,100,1,0,1,2,1,5,0,0,0,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
'''
    font=max(17,min(34,int(380/max(1,len(name))/.65)))
    for scene in plan:
        y=band_position(scene)+48
        ass+=f'Dialogue: 0,{stamp(scene.start)},{stamp(scene.end)},Name,,0,0,0,,{{\\pos(396,{y})\\fs{font}}}'+name+'\n'
    (scratch/'dynamic-labels.ass').write_text(ass,encoding='utf-8')


def contextual_end(analysis,duration,score):
    # No silence/volume-based final cuts. Only independently validated,
    # complete stories with evidence and room for a safe trailing margin.
    from publisher_local.gemini_api import validate_analysis,usable_for_review
    if not isinstance(analysis,dict):return duration
    checked=validate_analysis(analysis,duration,analysis.get('continuity_candidate_ids',()))
    if not checked or not usable_for_review(checked,duration,score,capture_accepted=True):return duration
    if checked['start_seconds']>15:return duration
    end=max([checked['end_seconds']]+[e['end_seconds'] for e in checked['evidence']])
    proposed=min(duration,math.ceil(end+3.))
    return proposed if proposed>=15 and duration-proposed>=5 else duration

def stabilize_framed_inset(plan,samples,w,h,*,proof_only=False):
    from .framed_inset import prove
    proven=prove(plan,samples,w,h)
    return proven if proof_only else (proven or plan)
