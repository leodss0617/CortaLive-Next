"""Conservative main-content crop from repeated source face or localized motion evidence.
Never identify participants, remove camera roles, or guess a narrow crop of a wide scene.
"""
from dataclasses import replace
import math
import numpy as np

def inside(f,c):
    if not c:return False
    x,y,w,h,*_=f;a,b,g,k=c
    return a-.015<=x+w/2<=a+g+.015 and b-.015<=y+h/2<=b+k+.015

def safe_region(face_rows,motion_rows,camera,detail_rows=()):
    n=len(face_rows)
    if n<3:return ()
    # A real main subject must repeat, not merely appear as a single detector hit.
    rows=[[f for f in fs if f[2]>=.055 and f[3]>=.10 and not inside(f,camera)] for fs in face_rows]
    valid=[f for fs in rows for f in fs]
    hits=sum(bool(fs) for fs in rows)
    face_ok=hits>=max(3,math.ceil(n*.48))
    motion_ok=len(motion_rows)>=max(3,math.ceil((n-1)*.45))
    detail_ok=len(detail_rows)>=max(3,math.ceil(n*.70))
    if not face_ok and not motion_ok and not detail_ok:return ()
    intervals=[]
    if face_ok:
        intervals.extend((max(0,f[0]-max(.10,f[2]*.85)),min(1,f[0]+f[2]+max(.10,f[2]*.85))) for f in valid)
    if motion_ok or len(motion_rows)>=3:
        # Repeated peripheral movement vetoes a too-tight crop. A single
        # residual flow observation is ambiguous after camera movement.
        intervals.extend((max(0,a-.065),min(1,b+.065)) for a,b in motion_rows)
    if not face_ok and not motion_ok and detail_ok:
        intervals.extend((max(0,a-.035),min(1,b+.035)) for a,b in detail_rows)
    if not intervals:return ()
    lo=min(a for a,b in intervals);hi=max(b for a,b in intervals)
    width=max(.57 if face_ok else (.65 if motion_ok else .74),hi-lo+.045)
    # Relax to full source if several people, motion, or items occupy the width.
    if width>.82:return ()
    center=(lo+hi)/2
    x=max(0,min(1-width,center-width/2))
    if lo<x-.002 or hi>x+width+.002:return ()
    return (x,0.,width,1.)

def motion_span(a,b,camera):
    import cv2
    a=np.asarray(a,np.float32);b=np.asarray(b,np.float32)
    if a.shape!=b.shape or a.ndim!=2:return None
    h,w=a.shape
    if h<30 or w<30:return None
    # Register a limited camera translation; if camera moved broadly or the shot
    # changed, abstain instead of treating background motion as action.
    aa=a.copy();bb=b.copy()
    for q in (aa,bb):
        q[:int(.43*h),:int(.13*w)]=float(np.median(q))
        if camera:
            x,y,g,k=camera
            q[int(y*h):math.ceil((y+k)*h),int(x*w):math.ceil((x+g)*w)]=float(np.median(q))
    shift,response=cv2.phaseCorrelate(aa,bb)
    if response<.28 or abs(shift[0])>w*.075 or abs(shift[1])>h*.10:return None
    m=np.float32([[1,0,shift[0]],[0,1,shift[1]]])
    aligned=cv2.warpAffine(a,m,(w,h),borderMode=cv2.BORDER_REPLICATE)
    diff=np.abs(b-aligned)
    if float(np.median(diff))>13.:return None
    z=(diff>max(23.,float(np.median(diff))*3+4)).astype('uint8')
    z[:int(.43*h),:int(.13*w)]=0
    z[:4,:]=z[-4:,:]=0;z[:,:4]=z[:,-4:]=0
    if camera:
        x,y,g,k=camera
        z[max(0,int(y*h)-4):min(h,math.ceil((y+k)*h)+4),max(0,int(x*w)-4):min(w,math.ceil((x+g)*w)+4)]=0
    z=cv2.morphologyEx(z,cv2.MORPH_OPEN,np.ones((3,3),np.uint8))
    n,labels,stats,_=cv2.connectedComponentsWithStats(z)
    keep=np.zeros_like(z)
    for i in range(1,n):
        x,y,ww,hh,ar=stats[i]
        if ar>=max(14,.0015*w*h):keep[labels==i]=1
    ys,xs=np.where(keep)
    if len(xs)<.006*w*h:return None
    if len(xs)>.28*w*h:return (0.,1.)
    return (float(np.quantile(xs,.03))/w,float(np.quantile(xs,.97))/w)

def detail_span(gray,camera):
    import cv2
    a=np.asarray(gray,np.float32); h,w=a.shape
    # Ignore known inset and chat overlay. Strong edges of the main image
    # provide a conservative visible-detail envelope for an object shot.
    dx=cv2.Sobel(a,cv2.CV_32F,1,0,ksize=3)
    dy=cv2.Sobel(a,cv2.CV_32F,0,1,ksize=3)
    g=np.minimum(np.hypot(dx,dy),180.)
    g[g<38]=0
    g[:int(h*.46),:int(w*.14)]=0
    if camera:
        x,y,bw,bh=camera
        g[max(0,int(y*h)-3):min(h,math.ceil((y+bh)*h)+3),max(0,int(x*w)-3):min(w,math.ceil((x+bw)*w)+3)]=0
    g[:3,:]=g[-3:,:]=0;g[:,:3]=g[:,-3:]=0
    profile=g.sum(0)
    total=float(profile.sum())
    if total<10000:return None
    cdf=np.cumsum(profile)/total
    lo=int(np.searchsorted(cdf,.075))/w;hi=(int(np.searchsorted(cdf,.925))+1)/w
    if hi-lo>.80:return None
    return lo,hi

def _one(sc,samples):
    relevant=[(t,fs,g) for t,fs,g in samples if sc.start<=t<sc.end]
    if len(relevant)<3:return ()
    motion=[]
    for (t,fs,a),(u,gs,b) in zip(relevant,relevant[1:]):
        if u-t>5.5:continue
        z=motion_span(a,b,sc.camera)
        if z:motion.append(z)
    details=[d for t,fs,g in relevant if (d:=detail_span(g,sc.camera))]
    return safe_region([fs for t,fs,g in relevant],motion,sc.camera,details)

def apply(plan,samples,w,h):
    from .dynamic_layout import _retry_slice
    if not samples or w<=h*1.2:return plan
    import cv2
    samples=[(t,fs,cv2.resize(g,(320,180),interpolation=cv2.INTER_AREA) if g.shape!=(180,320) else g) for t,fs,g in samples]
    out=[]
    for sc in plan:
        if sc.main_first or sc.effect!='none' or sc.mode not in ('content','reaction','reaction_large') or (sc.mode=='content' and not sc.camera and not sc.preserve) or sc.end-sc.start<5:
            out.append(sc);continue
        crop=_one(sc,samples)
        if crop or sc.end-sc.start<=32:
            out.append(replace(sc,main_crop=crop));continue
        # Long same-role shots can move across the source. Test local windows,
        # then merge compatible adjacent crops to avoid unnecessary zoom jumps.
        count=math.ceil((sc.end-sc.start)/20.)
        boundaries=[sc.start+(sc.end-sc.start)*i/count for i in range(count+1)]
        chunks=[]
        for a,b in zip(boundaries,boundaries[1:]):
            part=_retry_slice(sc,a,b)
            r=_one(part,samples)
            if chunks:
                prev=chunks[-1];old=prev.main_crop
                union=()
                if old and r:
                    l=min(old[0],r[0]);right=max(old[0]+old[2],r[0]+r[2])
                    if right-l<=.82 and abs(old[0]-r[0])<.20:
                        union=(l,0.,right-l,1.)
                if union or (not old and not r):
                    chunks[-1]=replace(_retry_slice(sc,prev.start,b),main_crop=union);continue
            chunks.append(replace(part,main_crop=r))
        # No local evidence = original scene, no invented crop.
        out.extend(chunks if any(c.main_crop for c in chunks) else [sc])
    return out
