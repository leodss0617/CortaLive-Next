"""Recover a dim, mid-side webcam only from three measured independent seams."""
import math
import numpy as np

def _frames(rows):
    f=[g for g in rows if g is not None and getattr(g,'shape',None)==(360,640)]
    if len(f)<4:return None
    return np.stack([f[i] for i in np.unique(np.round(np.linspace(0,len(f)-1,min(11,len(f)))).astype(int))]).astype(np.int16)

def _peaks(profile,lo,hi,limit=16):
    keep=[]
    for j in sorted(range(lo,hi),key=lambda j:float(profile[j]),reverse=True):
        if profile[j]<5:break
        if any(abs(j-x)<=3 for x in keep):continue
        keep.append(j)
        if len(keep)>=limit:break
    return keep

def _near(profile,k):
    lo=max(0,k-9);hi=min(len(profile),k+10)
    neighbors=np.r_[profile[lo:max(lo,k-2)],profile[min(hi,k+3):hi]]
    return max(1.,float(np.median(neighbors))) if len(neighbors) else 1.

def _edge(stack,k,lo,hi,axis,strong=False):
    # Use the exact edge and corroborate the same one in original frames,
    # with only a 1-pixel tolerance for scale sampling.
    if axis==0:q=np.abs(np.diff(stack[:,:,lo:hi],axis=1))
    else:q=np.abs(np.diff(stack[:,lo:hi,:],axis=2)).transpose(0,2,1)
    k-=1
    if k<2 or k+2>=q.shape[1] or q.shape[2]<30:return None
    profile=np.median(q.mean(2),axis=0)
    if profile[k]<(16. if strong else 5.5) or profile[k]<_near(profile,k)*(1.8 if strong else 2.3):return None
    z=q[:,k-1:k+2,:].max(1)
    coverage=(z>=(12 if strong else 6)).mean(1)
    if strong and np.median(coverage)<.58:return None
    votes=(z.mean(1)>=(17 if strong else 6)) & (coverage>=(.42 if strong else .55))
    if np.mean(votes)<.80:return None
    return float(profile[k]),float(np.mean(votes))

def _geometry(stack,t,r,b):
    if not (50<=t<b<=312 and 75<=r<=218 and 50<=b-t<=126 and 1.50<=r/(b-t)<=2.15):return None
    top=_edge(stack,t,5,r-5,0)
    bottom=_edge(stack,b,5,r-5,0,strong=True)
    side=_edge(stack,r,t+4,b-4,1)
    if not (top and bottom and side):return None
    q=stack[:,t:b,:r]
    if np.median(q.mean((1,2)))>45 or np.median(q.std((1,2)))<12:return None
    d=np.abs(np.diff(stack,axis=0))
    # A second active scene, not a single large presenter on a dark wall.
    outside=d[:,:,r+8:]
    if sum((z>=18).mean()>=.025 for z in outside)<2:return None
    if not any((z>=18).mean()>=.09 and a[t:t+max(12,(b-t)//3),:r].mean()<9 for z,a in zip(outside,d)):return None
    if np.median(d[:,t:b,:r].mean((1,2)))<1.8:return None
    return top[0]+bottom[0]+side[0]

def _face_proof(stack,t,r,b,cancel_event=None):
    import cv2
    from .framing_ai import MODEL
    if not MODEL.is_file():return False
    try:det=cv2.FaceDetectorYN.create(str(MODEL),'',(640,360),.65,.3,40)
    except Exception:return False
    hits=[];faces=[]
    for g in stack:
        if cancel_event is not None and cancel_event.is_set():raise InterruptedError()
        roi=g[t:b,:r].astype(np.uint8)
        color=cv2.cvtColor(cv2.resize(roi,(640,360)),cv2.COLOR_GRAY2BGR)
        _,fs=det.detect(color)
        candidates=[z for z in (fs if fs is not None else ()) if z[-1]>=.80 and 45<=z[2]<=430 and 60<=z[3]<=340 and 0<=z[0]+z[2]/2<=640 and 0<=z[1]+z[3]/2<=360]
        if len(candidates)!=1:continue
        q=candidates[0];x,y,w,h=map(float,q[:4])
        x0=max(0,round(x));y0=max(0,round(y));x1=min(640,round(x+w));y1=min(360,round(y+h))
        if x1-x0<25 or y1-y0<25:continue
        hits.append(q);faces.append(cv2.resize(color[y0:y1,x0:x1,0],(32,32)).astype(np.int16))
    if len(hits)<max(3,math.ceil(len(stack)*.73)):return False
    return len(faces)>=3 and np.median([np.abs(a-b).mean() for a,b in zip(faces,faces[1:])])>=3.

def _left(stack,cancel_event):
    q=np.abs(np.diff(stack[:,:,6:120],axis=1))
    profile=np.median(q.mean(2),axis=0)
    peaks=_peaks(profile,50,309,limit=28)
    candidates=[]
    for j in peaks:
        t=j+1
        for k in peaks:
            b=k+1
            if not 50<=b-t<=126:continue
            lo=max(75,math.ceil((b-t)*1.50));hi=min(218,math.floor((b-t)*2.15))
            if hi<=lo:continue
            vx=np.abs(np.diff(stack[:,t+4:b-4,:],axis=2));v=np.median(vx.mean(1),axis=0)
            for i in _peaks(v,lo-1,hi,limit=3):
                r=i+1
                score=_geometry(stack,t,r,b)
                if score is not None:candidates.append((score,t,r,b))
    for _,t,r,b in sorted(candidates,reverse=True)[:6]:
        if _face_proof(stack,t,r,b,cancel_event):return (0.,t/360,r/640,(b-t)/360)
    return ()

def detect(frames,cancel_event=None):
    stack=_frames(frames)
    if stack is None:return ()
    left=_left(stack,cancel_event)
    right=_left(stack[:,:,::-1],cancel_event)
    if bool(left)==bool(right):return ()
    return left or (1-right[2],right[1],right[2],right[3])

def prove_known(rect,frames,cancel_event=None):
    if len(rect)!=4:return False
    x,y,w,h=rect
    if not (0.10<=y and y+h<=.87 and (.006>=x or x+w>=.994)):return False
    stack=_frames(frames)
    if stack is None:return False
    if x>.5:stack=stack[:,:,::-1]
    t,r,b=round(y*360),round(w*640),round((y+h)*360)
    return _geometry(stack,t,r,b) is not None and _face_proof(stack,t,r,b,cancel_event)

def _current_edges(g,rect):
    if rect[0]>.5:g=g[:,::-1]
    _,y,w,h=rect;t,r,b=round(y*360),round(w*640),round((y+h)*360)
    g=g.astype(np.int16)
    a=np.abs(np.diff(g,axis=0));v=np.abs(np.diff(g,axis=1))
    top=a[t-2:t+1,5:r-5].max(0)
    bot=a[b-2:b+1,5:r-5].max(0)
    side=v[t+4:b-4,r-2:r+1].max(1)
    return (top.mean()>=5 and (top>=6).mean()>=.45,
            side.mean()>=6 and (side>=6).mean()>=.45,
            bot.mean()>=14 and (bot>=12).mean()>=.35)

def timeline(layout,rows,duration,cancel_event=None,refine_boundary=None):
    # Fresh evidence in multiple <=30-second windows; no camera propagation
    # through an unobserved source interval or a new central full-size face.
    rows=sorted(rows,key=lambda r:r[0])
    if len(rows)<4 or rows[0][0]>4 or duration-rows[-1][0]>6 or any(v[0]-u[0]>6 for u,v in zip(rows,rows[1:])):return None
    known=();windows=[];anchors=[]
    count=max(1,math.ceil(duration/30.))
    for i in range(count):
        if cancel_event is not None and cancel_event.is_set():raise InterruptedError()
        a=duration*i/count;b=duration*(i+1)/count
        local=[(t,fs,g) for t,fs,g in rows if a<=t<b]
        frames=[g for t,fs,g in local]
        if known:
            box=known if prove_known(known,frames,cancel_event) else ()
        else:box=detect(frames,cancel_event)
        if not box:continue
        if known and not layout.same_camera(known,box):return None
        known=known or box;windows.append((a,b))
        anchors.extend(layout.inset_signature(g,known) for t,fs,g in local if all(_current_edges(g,known)))
    if not known or not anchors:return None
    anchors=[a for i,a in enumerate(anchors) if layout.same_inset_pixels(a,anchors[:i]+anchors[i+1:])]
    if len(anchors)<3:return None
    roles=[]
    for t,faces,g in rows:
        if cancel_event is not None and cancel_event.is_set():raise InterruptedError()
        main=tuple(f for f in faces if f[2]>=.14 and f[3]>=.23 and .18<=f[0]+f[2]/2<=.82 and not layout._inside(f,known))
        edges=_current_edges(g,known)
        room=layout.same_inset_pixels(layout.inset_signature(g,known),anchors)
        inside=any(a<=t<b for a,b in windows)
        # No overlap ambiguity: preserve the whole source when central
        # person and measured inset are both visible.
        if main and not (all(edges) and room):roles.append((t,'solo',main));continue
        if main:roles.append((t,'content',()));continue
        if (inside and (all(edges) or (sum(edges)>=2 and room))) or (all(edges) and room):
            roles.append((t,'reaction',()));continue
        roles.append((t,'content',()))
    # An isolated face/panel observation cannot authorize a special crop.
    grouped=[]
    for row in roles:
        if grouped and grouped[-1][-1][1]==row[1]:grouped[-1].append(row)
        else:grouped.append([row])
    for run in grouped:
        if len(run)<2 and run[0][1]!='content':
            run[:]=[(t,'content',()) for t,_,_ in run]
    merged=[]
    for run in grouped:
        if merged and merged[-1][0][1]==run[0][1]:merged[-1].extend(run)
        else:merged.append(run)
    out=[];cursor=0.
    for i,run in enumerate(merged):
        mode=run[0][1]
        end=duration if i==len(merged)-1 else merged[i+1][0][0]
        exact=None
        if i<len(merged)-1 and mode!='content':
            left,right=run[-1][0],merged[i+1][0][0]
            if merged[i+1][0][1]!='content':exact=refine_boundary(left,right,None) if refine_boundary else None
            if exact is not None and left<exact<right:end=exact
            else:end=left;exact=None
        if end>cursor:
            focus=tuple((max(0.,t-cursor),f[0]+f[2]/2) for t,_,fs in run for f in fs[:1] if cursor<=t<end)
            out.append(layout.Scene(cursor,end,mode,camera=known if mode=='reaction' else (),focus=focus if mode=='solo' else (),preserve=mode!='solo',native_camera=mode=='reaction'))
        cursor=end
        if i<len(merged)-1:
            nxt=merged[i+1][0][0]
            if mode!='content' and end<nxt and exact is None:
                if nxt>cursor:out.append(layout.Scene(cursor,nxt,'content',preserve=True))
                cursor=nxt
    from dataclasses import replace
    combined=[]
    for s in out:
        if combined and s.mode=='content' and combined[-1].mode=='content' and abs(combined[-1].end-s.start)<.01:
            combined[-1]=replace(combined[-1],end=s.end)
        else:combined.append(s)
    return combined if any(s.camera for s in combined) else None


def recover_source(layout,source,start,duration,cancel_event=None,composition_samples=None):
    if not 12<=duration<=480:return None
    import cv2,time
    from .framing_ai import MODEL
    if not MODEL.is_file():return None
    try:det=cv2.FaceDetectorYN.create(str(MODEL),'',(640,360),.65,.3,40)
    except Exception:return None
    deadline=time.monotonic()+55.
    cap=cv2.VideoCapture(str(source));rows=[]
    try:
        step=max(3.,duration/90.)
        points=np.arange(0,duration,step)
        for t in points:
            if cancel_event is not None and cancel_event.is_set():raise InterruptedError()
            if time.monotonic()>deadline:return None
            t=float(t)
            cap.set(cv2.CAP_PROP_POS_MSEC,(start+t)*1000)
            ok,frame=cap.read()
            if not ok:continue
            pos=cap.get(cv2.CAP_PROP_POS_MSEC)/1000
            if pos>0 and abs(pos-start-t)>.5:continue
            h,w=frame.shape[:2]
            if w<h*1.2:return None
            color=cv2.resize(frame,(640,360),interpolation=cv2.INTER_AREA)
            _,fs=det.detect(color)
            faces=tuple(tuple(float(v)/q for v,q in zip(f[:4],(640,360,640,360))) for f in (fs if fs is not None else ()) if f[-1]>=.82)
            rows.append((t,faces,cv2.cvtColor(color,cv2.COLOR_BGR2GRAY)))
    finally:cap.release()
    p=timeline(layout,rows,duration,cancel_event,layout.layout_boundary_refiner(source,start,cancel_event=cancel_event))
    if p and composition_samples is not None:composition_samples.extend(rows)
    return p
