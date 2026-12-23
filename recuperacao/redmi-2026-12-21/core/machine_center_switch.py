"""Recover a verified centrally isolated facecam alternating with a corner inset.
Only applies to automatic all-content plans. Preserve uncertain content.
"""
import math, time
import numpy as np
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




def _central(gray):
    h,w=gray.shape
    bright=gray>32
    bright[:3]=False;bright[-3:]=False;bright[:,:6]=False;bright[:,-6:]=False
    xs=np.where(bright.sum(axis=0)>=max(4,round(.035*h)))[0]
    ys=np.where(bright.sum(axis=1)>=max(6,round(.029*w)))[0]
    if len(xs)<2 or len(ys)<2:return None
    x0,x1=int(xs[0]),int(xs[-1]+1);y0,y1=int(ys[0]),int(ys[-1]+1)
    bw,bh=x1-x0,y1-y0
    if not (.15*w<=x0<=.42*w and .06*h<=y0<=.42*h and .28*w<=bw<=.67*w and .25*h<=bh<=.72*h and x1<=.88*w and y1<=.93*h):return None
    roi=gray[y0:y1,x0:x1]
    outside=bright.sum()-bright[y0:y1,x0:x1].sum()
    if outside>0.022*(w*h-bw*bh) or roi.std()<18 or np.mean(roi>32)<.22:return None
    return (x0/w,y0/h,bw/w,bh/h)

def _runs(values):
    out=[]
    for i,value in enumerate(values):
        if not out or value!=out[-1][0]:out.append([value,i,i+1])
        else:out[-1][2]=i+1
    return out

def recover(layout,source,start,duration,plan,cancel_event=None,*,frames=None,rate=1.):
    if not 24<=duration<=720:return None
    if not plan or any(s.mode!='content' or s.camera or s.main_first for s in plan):return None
    import cv2
    from .camera_single import resolve_haar_cascade
    # The final review already decoded both videos at this sampling rate.
    # Reuse the original frames; don't add another scan to ordinary clips.
    if frames is None or rate<.5 or len(frames)<math.floor(duration*rate)-2:return None
    rects=[_central(g) for g in frames]
    runs=_runs([bool(b) for b in rects])
    # Small flickers are not evidence of a camera switch: join only equal neighbors.
    i=1
    while i<len(runs)-1:
        k,a,b=runs[i]
        if (b-a)/rate<=2 and runs[i-1][0]==runs[i+1][0]:
            runs[i-1][2]=runs[i+1][2];del runs[i:i+2]
        else:i+=1
    if len(runs)>8 or not any(k and (b-a)/rate>=8 for k,a,b in runs) or not any(not k and (b-a)/rate>=12 for k,a,b in runs):return None
    haar=resolve_haar_cascade(cv2)
    if not haar:return None
    detector=cv2.CascadeClassifier(haar);profile=layout.profile_detector(cv2,haar)
    if detector.empty():return None
    out=[];references=[];react=[]
    for k,a,b in runs:
        if cancel_event is not None and cancel_event.is_set():raise InterruptedError()
        if not k or (b-a)/rate<8:continue
        boxes=[r for r in rects[a:b] if r is not None]
        if len(boxes)<.85*(b-a):continue
        box=tuple(float(x) for x in np.median(boxes,axis=0))
        if sum(max(abs(x-y) for x,y in zip(q,box))<.065 for q in boxes)<.80*len(boxes):continue
        x,y,w,h=box;hits=0;refs=[]
        for j in np.unique(np.round(np.linspace(a,b-1,min(10,b-a))).astype(int)):
            frame=frames[j]
            if rects[j] is None:continue
            crop=frame[round(y*180):round((y+h)*180),round(x*320):round((x+w)*320)]
            if crop.size<500:continue
            crop=cv2.resize(crop,(320,180),interpolation=cv2.INTER_LINEAR)
            faces=layout.find_faces(crop,detector,profile,4)
            if faces and any(.08<=fw/320<=.55 and .1<=fh/180<=.85 for fx,fy,fw,fh in faces):
                hits+=1
            sig=inset_signature(frame,box)
            if sig is not None:refs.append(sig)
        if hits>=2 and len(refs)>=4:
            references.extend(refs);out.append((a,b,'solo',box))
    if not out:return None
    # Verify both separated windows in each gameplay stretch. Do not invent
    # a corner based on a face or color in the game. Require the same room.
    deadline=time.monotonic()+45
    for k,a,b in runs:
        if k or (b-a)/rate<14 or time.monotonic()>deadline:continue
        if cancel_event is not None and cancel_event.is_set():raise InterruptedError()
        span=(b-a)/rate;w=min(14.,max(8.,span/3))
        anchors=[a/rate+max(0,(span-w)*q) for q in (.22,.78)] 
        cams=[]
        for t in anchors:
            if time.monotonic()>deadline:break
            found=layout.verified_webcams(source,start+t,w,(),(),cancel_event)
            if len(found)!=1:break
            cam=found[0]
            if not (cam[0]<.08 or cam[0]+cam[2]>.92):break
            cams.append(cam)
        if len(cams)!=2 or not layout.same_camera(*cams):continue
        box=cams[0]
        votes=sum(same_inset_pixels(inset_signature(frames[j],box),references)
                  for j in np.unique(np.round(np.linspace(a,b-1,min(12,b-a))).astype(int)))
        if votes<2:continue
        react.append((a,b,'reaction',box))
    # This specialized recovery needs positive evidence of both modes.
    if not react:return None
    lookup={(a,b):(mode,box) for a,b,mode,box in out+react}
    # +/- a frame around a coarse boundary: preserve complete picture if
    # a tail was not positively classified; hard cuts refined by existing tool.
    refine=layout.layout_boundary_refiner(source,start,cancel_event=cancel_event)
    bounds=[0.]
    for l,r in zip(runs,runs[1:]):
        t=float(l[2])/rate;cut=refine(max(0,t-1.3),min(duration,t+.6),t)
        bounds.append(round((cut if cut is not None else t)*24)/24)
    bounds.append(duration)
    result=[]
    for i,(k,a,b) in enumerate(runs):
        left,right=bounds[i:i+2]
        if right<=left:continue
        mode,box=lookup.get((a,b),('content',()))
        result.append(layout.Scene(left,right,mode,camera=box,preserve=True))
    if not any(s.mode=='solo' and s.camera for s in result) or not any(s.mode=='reaction' and s.camera for s in result):return None
    return result
