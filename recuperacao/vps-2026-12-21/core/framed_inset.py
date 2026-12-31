"""Reconcile an already proposed webcam only with strong, repeated four-border proof."""
import math
import numpy as np
from dataclasses import replace

def _peaks(profile,center,radius,margin):
    result=[]
    for p in sorted(range(max(margin,round(center-radius)),min(len(profile)-margin,round(center+radius)+1)),key=lambda p:float(profile[p]),reverse=True):
        if profile[p]<20:break
        if any(abs(p-q)<3 for q in result):continue
        result.append(p)
        if len(result)>=5:break
    return [p+1 for p in result]

def _sides(vx,hy,l,t,r,b):
    return (vx[:,t:b,l-2:l+1].max(2),vx[:,t:b,r-2:r+1].max(2),
            hy[:,t-2:t+1,l:r].max(1),hy[:,b-2:b+1,l:r].max(1))

def _score(vx,hy,l,t,r,b,strict=True,*,temporal_fraction=.80):
    support=.95 if strict else .90
    values=[]
    for s in _sides(vx,hy,l,t,r,b):
        if np.mean((s>=15).mean(1)>=support)<temporal_fraction or np.median(s.mean(1))<25:return None
        values.append(float(np.median(s.mean(1))))
    return sum(values)

def measured_box(frames,old,w,h):
    if len(frames)<4 or w<=h*1.2:return ()
    H,W=frames[0].shape
    if W<500 or H<280 or any(g.shape!=(H,W) for g in frames):return ()
    if not all(math.isfinite(v) for v in old):return ()
    x,y,bw,bh=old
    if not (.12<=bw<=.42 and .12<=bh<=.48 and (x+bw<=.48 or x>=.52)):return ()
    l,t,r,b=x*W,y*H,(x+bw)*W,(y+bh)*H
    f=np.stack([frames[i] for i in np.unique(np.round(np.linspace(0,len(frames)-1,min(9,len(frames)))).astype(int))]).astype(np.int16)
    vx=np.abs(np.diff(f,axis=2));hy=np.abs(np.diff(f,axis=1))
    v=np.median(vx[:,round(t+(b-t)*.22):round(b-(b-t)*.22),:].mean(1),axis=0)
    u=np.median(hy[:,:,round(l+(r-l)*.22):round(r-(r-l)*.22)].mean(2),axis=0)
    L,R=_peaks(v,l,.085*W,round(.025*W)),_peaks(v,r,.085*W,round(.025*W))
    T,B=_peaks(u,t,.060*H,round(.025*H)),_peaks(u,b,.060*H,round(.025*H))
    candidates=[]
    for ll in L:
      for rr in R:
       for tt in T:
        for bb in B:
         nw,nh=(rr-ll)/W,(bb-tt)/H
         if not (.12<=nw<=.36 and .12<=nh<=.48 and 1.25<=nw*w/(nh*h)<=2.6 and .58<=nw*nh/(bw*bh)<=1.25):continue
         inter=max(0,min(rr,r)-max(ll,l))*max(0,min(bb,b)-max(tt,t))
         if inter<.65*min((rr-ll)*(bb-tt),(r-l)*(b-t)):continue
         score=_score(vx,hy,ll,tt,rr,bb)
         if score is not None:candidates.append((score,(ll,tt,rr,bb)))
    if not candidates:return ()
    score,box=max(candidates)
    # Ambiguous competing borders are not a reliable crop.
    if any(s>=score*.95 and max(abs(a-b) for a,b in zip(box,q))>4 for s,q in candidates):return ()
    return box

def prove(plan,samples,w,h):
    if not plan or w<=h*1.2 or any(s.main_first or s.effect!='none' or s.content_panels or s.mode not in ('content','reaction','reaction_large') or (not s.camera and not s.preserve) for s in plan):return None
    cams=[s for s in plan if s.camera]
    if not cams or sum(s.end-s.start for s in cams)<.70*(plan[-1].end-plan[0].start):return None
    old=max(cams,key=lambda s:s.end-s.start).camera
    from .dynamic_layout import same_camera
    if any(not same_camera(old,s.camera) for s in cams):return None
    a,b=plan[0].start,plan[-1].end
    rows=sorted({round(t,3):(t,fs,g) for t,fs,g in samples if a<=t<b and getattr(g,'ndim',0)==2 and g.shape[1]>=500 and g.shape[0]>=280}.values())
    separated=[]
    for row in rows:
        if not separated or row[0]-separated[-1][0]>=.75:separated.append(row)
    rows=separated
    # Do not infer a stationary layout across absent footage.
    if len(rows)<4 or rows[0][0]-a>9 or b-rows[-1][0]>9 or any(v[0]-u[0]>9. for u,v in zip(rows,rows[1:])):return None
    box=measured_box([g for _,_,g in rows],old,w,h)
    if not box:return None
    l,t,r,bt=box;H,W=rows[0][2].shape
    if any(g.shape!=(H,W) for _,_,g in rows):return None
    # Retain an already measured native seam if the independent source
    # proves the very same pixels (a two-pixel border sampling oscillation
    # is not another camera). The old bounds must pass the four actual
    # edge checks in every local window below, rather than merely overlap.
    x0,y0,cw,ch=old
    old_box=(round(x0*W),round(y0*H),round((x0+cw)*W),round((y0+ch)*H))
    keep_old=all(s.camera==old and s.native_camera for s in cams) and max(abs(a-b) for a,b in zip(old_box,box))<=2
    if keep_old:
        l,t,r,bt=old_box
    # Independent local evidence in each <=40-second window; not one face
    # or one static overlay carried across an entire live.
    import cv2
    from .framing_ai import MODEL
    if not MODEL.is_file():return None
    try:det=cv2.FaceDetectorYN.create(str(MODEL),'',(640,360),.65,.3,40)
    except Exception:return None
    count=max(1,math.ceil((b-a)/40))
    for i in range(count):
        u=a+(b-a)*i/count;v=a+(b-a)*(i+1)/count
        local=[g for at,_,g in rows if u<=at<v]
        if len(local)<3:return None
        f=np.stack(local).astype(np.int16)
        if _score(np.abs(np.diff(f,axis=2)),np.abs(np.diff(f,axis=1)),l,t,r,bt,False,temporal_fraction=1.) is None:return None
        hits=0
        for j in np.unique(np.round(np.linspace(0,len(local)-1,min(3,len(local)))).astype(int)):
            roi=local[j][t:bt,l:r]
            _,fs=det.detect(cv2.cvtColor(cv2.resize(roi,(640,360)),cv2.COLOR_GRAY2BGR))
            if fs is not None and any(q[-1]>=.75 and 0<=q[0]+q[2]/2<=640 and 0<=q[1]+q[3]/2<=360 and 35<=q[2]<=590 and 45<=q[3]<=360 for q in fs):hits+=1
        if hits<2:return None
    rect=old if keep_old else (l/W,t/H,(r-l)/W,(bt-t)/H)
    out=[]
    for s in plan:
        if s.camera==rect and s.native_camera and s.mode in ('reaction','reaction_large'):out.append(s);continue
        # Do not carry a crop inferred around a different or missing camera.
        out.append(replace(s,mode='reaction',camera=rect,main_crop=(),faces=(),tracks=(),focus=(),preserve=True,native_camera=True))
    return out

def stabilize(plan,samples,w,h):
    return prove(plan,samples,w,h) or plan
