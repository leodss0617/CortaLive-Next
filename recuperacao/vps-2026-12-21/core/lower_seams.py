"""Recover a lower corner inset only when two fixed seams and faces agree."""
from dataclasses import replace
from collections import Counter
import math
import time

def recover(layout,source,start,duration,plan,cancel_event):
    import cv2
    import numpy as np
    from .framing_ai import MODEL,score
    if duration<7 or not MODEL.is_file() or not plan:return None
    cap=cv2.VideoCapture(str(source))
    if not cap.isOpened():return None
    deadline=time.monotonic()+43
    lut=np.rint(255*(np.arange(256)/255.)**.49).astype('uint8')
    count=max(8,min(82,math.ceil(duration/.88)+1))
    step=(duration-.12)/(count-1)
    points=[.06+i*step for i in range(count)]

    def read(t):
        if cancel_event is not None and cancel_event.is_set():raise InterruptedError()
        if time.monotonic()>deadline:raise TimeoutError()
        cap.set(cv2.CAP_PROP_POS_MSEC,(start+t)*1000)
        ok,im=cap.read()
        if not ok or im.shape[1]<1.5*im.shape[0]:return None,None
        f=cv2.resize(im,(640,360),interpolation=cv2.INTER_AREA)
        g=cv2.cvtColor(f,cv2.COLOR_BGR2GRAY)
        if np.median(g)<36:f,g=cv2.LUT(f,lut),cv2.LUT(g,lut)
        return f,g

    def strong(line,lo,hi):
        row=line[lo:hi]
        i=int(np.argmax(row))
        left=row[:max(0,i-3)]
        right=row[i+4:]
        second=max(left.max(initial=0),right.max(initial=0))
        return (lo+i+1) if row[i]>=12 and row[i]>=1.34*second else None

    def geometry(gray,right):
        g=np.fliplr(gray) if right else gray
        g=g.astype('float32')
        x=strong(np.abs(np.diff(g,axis=1))[240:341,:].mean(0),177,282)
        if x is None:return None
        y=strong(np.abs(np.diff(g,axis=0))[:,9:x-12].mean(1),177,267)
        if y is None or not (1.32<=x/(360-y)<=2.45):return None
        return x,y

    def near(a,b):
        return bool(a and b and max(abs(x-y) for x,y in zip(a,b))<=3)

    def measured(gray,right,target):
        if gray is None:return False
        g=(np.fliplr(gray) if right else gray).astype('float32')
        x,y=target
        v=np.abs(np.diff(g[243:339,:],axis=1))
        h=np.abs(np.diff(g[:,14:x-14],axis=0))
        vis=v[:,x-3:x+2];his=h[y-3:y+2,:]
        cv=float(vis.mean(0).max());ch=float(his.mean(1).max())
        return (cv>=8 and ch>=8 and cv>=1.8*float(np.median(v.mean(0)))
                and ch>=1.8*float(np.median(h.mean(1)))
                and np.count_nonzero(vis.max(1)>=7)>=.52*v.shape[0]
                and np.count_nonzero(his.max(0)>=7)>=.52*h.shape[1])

    def refine(lo,hi,target,right,first):
        for _ in range(6):
            if hi-lo<=.15:break
            m=(lo+hi)/2
            _,g=read(m)
            present=g is not None and (near(geometry(g,right),target) or measured(g,right,target))
            if present==first:hi=m
            else:lo=m
        # Favor the position where the corner is definitely present.
        return hi if first else lo

    try:
        frames=[];grays=[];obs={False:[],True:[]}
        for t in points:
            f,g=read(t);frames.append(f);grays.append(g)
            for right in obs:obs[right].append(geometry(g,right) if g is not None else None)
        detector=cv2.FaceDetectorYN.create(str(MODEL),'',(320,320),.62,.3,40)
        qualified=[]
        for right,series in obs.items():
            occurrence=Counter(x for x in series if x)
            targets=[]
            for target,_ in occurrence.most_common():
                if any(near(t,target) for t in targets):continue
                if sum(near(g,target) for g in series)<4:continue
                targets.append(target)
                if len(targets)>=3:break
            for target in targets:
              certified=[near(g,target) or measured(gray,right,target) for g,gray in zip(series,grays)]
              i=0
              while i<len(series):
                if not certified[i]:i+=1;continue
                begin=i;i+=1
                while i<len(series) and certified[i]:i+=1
                if i-begin<4 or points[i-1]-points[begin]<2.25:continue
                strict=sum(near(g,target) for g in series[begin:i])
                if strict<max(4,math.ceil((i-begin)*.38)):continue
                x,y=target
                w=x/640;h=1-y/360
                rect=(1-w if right else 0.,y/360,w,h)
                other=(0.,0.,1-w,1.) if right else (w,0.,1-w,1.)
                ids=np.unique(np.rint(np.linspace(begin,i-1,min(14,i-begin))).astype(int))
                evidence=[(int(j),score(cv2,detector,frames[j],rect) or 0.,
                           score(cv2,detector,frames[j],other) or 0.) for j in ids]
                faces=[j for j,inside,_ in evidence if inside>=.78]
                outside=sum(out>=.90 for _,_,out in evidence)
                if (len(faces)<max(3,math.ceil(len(ids)*.26))
                        or max(inside for _,inside,_ in evidence)<.89
                        or faces[0]-begin>max(3,(i-begin)//3)
                        or outside>=max(2,math.ceil(len(ids)*.35))):
                    continue
                a=0. if begin==0 else refine(points[begin-1],points[begin],(x,y),right,True)
                b=duration if i==len(points) else refine(points[i-1],points[i],(x,y),right,False)
                if b-a>=2.6:qualified.append((a,b,rect))
        qualified.sort()
        if not qualified or any(y[0] < x[1]+.15 for x,y in zip(qualified,qualified[1:])):return None
        # A short, visually continuous seam miss between two independently
        # verified runs must not flicker to fullscreen. Never bridge a cut.
        smooth=[]
        def corner_thumb(t,rect):
            f,_=read(t)
            if f is None:return None
            x,y,w,h=rect
            crop=f[round(y*360)+5:round((y+h)*360)-5,round(x*640)+5:round((x+w)*640)-5]
            return cv2.resize(crop,(24,16),interpolation=cv2.INTER_AREA).astype('float32')
        for a,b,rect in qualified:
            if smooth:
                u,v,old=smooth[-1]
                if 0<=a-v<.76 and min(v-u,b-a)>=4. and layout.same_camera(old,rect):
                    thumbs=[corner_thumb(t,old) for t in (max(u,v-.18),(v+a)*.5,min(b,a+.18))]
                    if all(t is not None for t in thumbs) and max(
                            float(np.abs(x-y).mean()) for x,y in zip(thumbs,thumbs[1:]))<30:
                        smooth[-1]=(u,b,old)
                        continue
            smooth.append((a,b,rect))
        # Keep uncertain intervals full-frame; never crop a participant on a guessed seam.
        fixed=[];cursor=0.
        for a,b,rect in smooth:
            if a-cursor>=.15:fixed.append(layout.Scene(cursor,a,'content',preserve=True))
            else:a=cursor
            fixed.append(layout.Scene(a,b,'reaction',camera=rect,preserve=True));cursor=b
        if duration-cursor>=.15:fixed.append(layout.Scene(cursor,duration,'content',preserve=True))
        elif fixed:fixed[-1]=replace(fixed[-1],end=duration)
        return fixed
    except (cv2.error,AttributeError,OSError,TimeoutError):
        return None
    finally:
        cap.release()

def reject_false_lower_panel(layout,source,start,duration,plan,cancel_event):
    """Reject only a single suspect lower panel with independent full-person evidence."""
    import cv2
    import numpy as np
    from .framing_ai import MODEL,score
    if not 8<=duration<=135 or len(plan)!=1 or not MODEL.is_file():return None
    s=plan[0]
    if s.mode!='reaction' or s.main_first or s.effect!='none' or len(s.camera)!=4:return None
    x,y,w,h=s.camera
    if not (.51<=y<=.77 and .26<=w<=.45 and y+h>=.963 and (x<.025 or x+w>.975)):return None
    right=x>.5
    vx=round(w*640);vy=round(y*360)
    c=cv2.VideoCapture(str(source))
    if not c.isOpened():return None
    deadline=time.monotonic()+14
    strong=edges=dark=0
    contrast_lut=np.rint(255*(np.arange(256)/255.)**.49).astype('uint8')
    detector=cv2.FaceDetectorYN.create(str(MODEL),'',(640,360),.62,.3,40)
    try:
        for q in (.05,.19,.34,.49,.64,.79,.94):
            if cancel_event is not None and cancel_event.is_set():raise InterruptedError()
            if time.monotonic()>deadline:return None
            c.set(cv2.CAP_PROP_POS_MSEC,1000*(start+duration*q));ok,img=c.read()
            if not ok or img.shape[1]<1.5*img.shape[0]:return None
            img=cv2.resize(img,(640,360),interpolation=cv2.INTER_AREA)
            if (score(cv2,detector,img,s.camera) or 0.)>=.70:return None
            detector.setInputSize((640,360));_,rows=detector.detect(img)
            for f in rows if rows is not None else ():
                fx,fy,fw,fh=map(float,f[:4]);cx=(fx+fw/2)/640;cy=(fy+fh/2)/360
                if f[-1]>=.88 and fw/640>=.10 and fh/360>=.22 and .29<=cx<=.76 and cy<.70 and (
                        (not right and fx/640>x+w+.025) or (right and (fx+fw)/640<x-.025)):
                    strong+=1;break
            g=cv2.cvtColor(img,cv2.COLOR_BGR2GRAY).astype('float32')
            if np.median(g)<=30 and (score(cv2,detector,cv2.LUT(img,contrast_lut),s.camera) or 0.)<.62:
                dark+=1
            if right:g=np.fliplr(g)
            vertical=np.abs(np.diff(g[243:339,:],axis=1))
            horiz=np.abs(np.diff(g[:,14:vx-14],axis=0))
            vx_band=vertical[:,vx-3:vx+2]
            vy_band=horiz[vy-3:vy+2,:]
            if (vx_band.mean(0).max()>=15 and vy_band.mean(1).max()>=15
                    and (vx_band.max(1)>=12).mean()>.68 and (vy_band.max(0)>=12).mean()>.68):
                edges+=1
        # No inset face was confirmed in seven independent samples.
        # If neither rectangular boundary repeats, keep the source whole;
        # this also protects full-frame scenes where every face is turned away.
        if edges==0 or (edges==1 and (strong>=6 or dark>=6)):
            return [layout.Scene(0,duration,'content',preserve=True)]
    except (cv2.error,AttributeError,OSError):
        return None
    finally:
        c.release()
    return None
