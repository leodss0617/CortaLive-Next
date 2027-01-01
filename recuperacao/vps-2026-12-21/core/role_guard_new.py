"""Independent final role corroboration: two repeated seams + actual face.
Only repair confident intervals; don't overwrite ambiguous/group/editorial scenes."""
import math
from dataclasses import replace
import numpy as np
from .framing_ai import MODEL
def _geom(gray):
    h,w=gray.shape
    result=[]
    for right in (False,True):
        for top in (False,True):
            a=gray[::-1] if top else gray
            if right:a=a[:,::-1]
            a=a.astype('float32')
            v=np.abs(np.diff(a,axis=1))[round(h*.82):round(h*.97),:]
            q=np.abs(np.diff(a,axis=0))[:,round(w*.025):round(w*.15)]
            lo,hi=round(w*.15),round(w*.48); ly,hy=round(h*.52),round(h*.85)
            x=lo+int(np.argmax(v.mean(0)[lo:hi]));y=ly+int(np.argmax(q.mean(1)[ly:hy]))
            bw=(x+1)/w;bh=1-(y+1)/h
            vx=v[:,x];hyv=q[y,:]
            if not (.68<=bw/bh<=1.65 and vx.mean()>=25 and hyv.mean()>=25 and (vx>=16).mean()>=.64 and (hyv>=16).mean()>=.64):continue
            # Verify both seams against the alternative nearby strips.
            vv=v.mean(0);hh=q.mean(1)
            if vx.mean()<1.65*np.median(vv[lo:hi]) or hyv.mean()<1.65*np.median(hh[ly:hy+1]):continue
            result.append((1-bw if right else 0.,0. if top else 1-bh,bw,bh))
    return result
def _face_corner_candidates(gray,faces):
    # Search measured paired seams near a small corner face, not the single
    # strongest edge (which can be a chat box or a window inside the webcam).
    h,w=gray.shape;result=[]
    for right in (False,True):
        for bottom in (False,True):
            near=[f for f in faces if f[4]>=.88 and .025<=f[2]<=.15 and .07<=f[3]<=.30
                  and (1-f[0]-f[2]/2 if right else f[0]+f[2]/2)<=.18
                  and (1-f[1]-f[3]/2 if bottom else f[1]+f[3]/2)<=.18]
            if not near:continue
            a=gray[::-1] if bottom else gray
            if right:a=a[:,::-1]
            a=a.astype('float32')
            vx=np.abs(np.diff(a,axis=1));hy=np.abs(np.diff(a,axis=0))
            for j in range(round(h*.16),round(h*.45)):
                for i in range(round(w*.15),round(w*.45)):
                    bw,bh=i/w,j/h
                    if not .68<=bw/bh<=1.65:continue
                    rect=(1-bw if right else 0.,1-bh if bottom else 0.,bw,bh)
                    if not any(_inside(f,rect) for f in near):continue
                    # Measure the actual full edges, not an interior window
                    # stripe. Neighboring pixels can straddle a scaled seam.
                    v=vx[3:j-2,max(0,i-2):i+1].max(1)
                    q=hy[max(0,j-2):j+1,3:i-2].max(0)
                    if v.size<12 or q.size<20:continue
                    if v.mean()<25 or q.mean()<21 or (v>=15).mean()<.72 or (q>=15).mean()<.50:continue
                    if not support(gray,rect):continue
                    # Each corner's nearest credible horizontal boundary is
                    # preferred to unrelated stronger edges farther below.
                    result.append((-float(min(v.mean(),q.mean()) + 15*((v>=15).mean()+(q>=15).mean())), j,i,rect))
    out=[]
    for right in (False,True):
        for bottom in (False,True):
            candidates=[r for r in result if (r[3][0]>.5)==right and (r[3][1]>.5)==bottom]
            keep=[]
            for _,j,i,rect in sorted(candidates):
                if any(max(abs(x-y) for x,y in zip(rect,b))<.025 for b in keep):continue
                keep.append(rect)
                if len(keep)>=5:break
            out.extend(keep)
    return out
def _near(a,b):
    return max(abs(x-y) for x,y in zip(a,b))<=.025
def _inside(f,b):
    x,y,w,h,c=f; a,d,v,z=b
    return a-.015<=x+w/2<=a+v+.015 and d-.015<=y+h/2<=d+z+.015 and w<=v*.85 and h<=z*1.20
def observations(frames,rate,cancel=None):
    import cv2
    if not MODEL.is_file():return []
    detector=cv2.FaceDetectorYN.create(str(MODEL),'',(640,360),.65,.3,40)
    step=max(1,round(rate*2));rows=[]
    for i in range(0,len(frames),step):
        if cancel is not None and cancel.is_set():raise InterruptedError()
        a=frames[i];a=cv2.resize(a,(320,180),interpolation=cv2.INTER_AREA)
        b=cv2.cvtColor(cv2.resize(a,(640,360)),cv2.COLOR_GRAY2BGR)
        _,fs=detector.detect(b)
        faces=[] if fs is None else [(float(f[0])/640,float(f[1])/360,float(f[2])/640,float(f[3])/360,float(f[-1])) for f in fs if f[-1]>=.82]
        rects=_geom(a)
        for r in _face_corner_candidates(a,faces):
            if not any(_near(q,r) for q in rects):rects.append(r)
        rows.append((i/rate,rects,faces,a))
    return rows
def support(gray,rect,weak=False):
    h,w=gray.shape;x,y,bw,bh=rect
    a=gray[::-1] if y<.1 else gray
    if x>.5:a=a[:,::-1]
    a=a.astype('float32');vx=round(bw*w)-1;hy=round((1-bh)*h)-1
    v=np.abs(np.diff(a,axis=1))[round(h*.82):round(h*.97),max(0,vx-2):vx+3]
    q=np.abs(np.diff(a,axis=0))[max(0,hy-2):hy+3,round(w*.025):round(w*.15)]
    if not v.size or not q.size:return False
    left=(v.mean(0).max()>=16 and (v.max(1)>=12).mean()>=.55)
    up=(q.mean(1).max()>=16 and (q.max(0)>=12).mean()>=.55)
    return (left or up) if weak else (left and up)
def decisions(rows):
    # Stabilize each actual corner geometry over multiple time-separated
    # frames, instead of letting a transient object edge redefine the inset.
    groups=[]
    for t,rects,faces,gray in rows:
        for rect in rects:
            group=next((g for g in groups if _near(g[0],rect)),None)
            if group is None:group=[rect,[]];groups.append(group)
            group[1].append((t,rect,any(_inside(f,rect) for f in faces)))
    ranked=[]
    for rect,v in groups:
        if len({t for t,r,f in v})>=4 and len({t for t,r,f in v if f})>=3:
            ranked.append((len({t for t,r,f in v}),tuple(float(q) for q in np.median([r for t,r,f in v],axis=0))))
    # Best stable box for each corner; different corners remain independent.
    targets=[]
    for _,r in sorted(ranked,key=lambda x:(-x[0],x[1][2]*x[1][3],x[1])):
        if not any((q[0]>.5)==(r[0]>.5) and (q[1]>.5)==(r[1]>.5) for q in targets):targets.append(r)
    support_rows=[[support(gray,r) or (support(gray,r,True) and any(_inside(f,r) for f in fs) and any(not _inside(f,r) for f in fs)) for r in targets] for t,rs,fs,gray in rows]
    # Establish contiguous seam runs with face confirmation on multiple observed samples.
    verified=set()
    for k,r in enumerate(targets):
        i=0
        while i<len(rows):
            if not support_rows[i][k]:i+=1;continue
            j=i+1
            while j<len(rows) and support_rows[j][k]:j+=1
            if j-i>=3 and sum(any(_inside(f,r) for f in rows[x][2]) for x in range(i,j))>=2:
                verified.update((x,k) for x in range(i,j))
            i=j
    out=[]
    def main(faces):
        if len(faces)!=1:return None
        x,y,w,h,c=faces[0];cx=x+w/2
        return cx if c>=.88 and w>=.085 and h>=.18 and .22<=cx<=.78 else None
    for i,(t,rects,faces,gray) in enumerate(rows):
        lo=max(0,i-2);hi=min(len(rows),i+3);confirmed=[]
        for k,r in enumerate(targets):
            hits=[j for j in range(lo,hi) if support_rows[j][k]]
            if (i,k) in verified or (support_rows[i][k] and len(hits)>=3 and any(any(_inside(f,r) for f in rows[j][2]) for j in hits)):
                confirmed.append(r)
        if len(confirmed)==1:out.append((t,'reaction',confirmed[0],None));continue
        if confirmed:out.append((t,'unknown',(),None));continue
        cx=main(faces)
        central=[(rows[j][0],main(rows[j][2])) for j in range(lo,hi) if not any(support_rows[j])]
        proven=[(q,v) for q,v in central if v is not None]
        if not any(support_rows[i]) and len(proven)>=3 and (cx is not None or not faces):
            out.append((t,'solo',(),cx));continue
        out.append((t,'unknown',(),None))
    return out
def correct(layout,frames,rate,plan,duration,cancel_event=None,*,rows=None):
    if duration<10 or not plan or any(s.main_first or s.effect!='none' or s.mode=='group' for s in plan):return None
    if rows is None:rows=observations(frames,rate,cancel_event)
    if len(rows)<5:return None
    d=decisions(rows);runs=[];i=0
    while i<len(d):
        t,mode,box,cx=d[i]
        if mode=='unknown':i+=1;continue
        j=i+1
        while j<len(d):
            if d[j][1]==mode and (mode!='reaction' or _near(d[j][2],box)):j+=1;continue
            # Only bridge brief missed samples when the same straight seams persist.
            if mode=='reaction' and j+1<len(d) and d[j][1]=='unknown' and d[j+1][1]==mode and _near(d[j+1][2],box) and (support(rows[j][3],box,True) and any(_inside(f,box) for f in rows[j][2])):j+=2;continue
            break
        # Solo promotion must meet the same four independent observations
        # as the final solo protection; otherwise a retry oscillates.
        required=4 if mode=='solo' else 3
        if j-i>=required:
            a=0. if i==0 else (d[i-1][0]+t)/2
            b=duration if j==len(d) else (d[j-1][0]+d[j][0])/2
            if b-a>=5.:
                focus=tuple((max(0,q-a),f) for q,m,r,f in d[i:j] if m=='solo' and f is not None)
                r=tuple(float(x) for x in np.median([r for q,m,r,f in d[i:j] if m=='reaction'],axis=0)) if mode=='reaction' else ()
                runs.append(layout.Scene(a,b,mode,camera=r,focus=focus,preserve=mode=='reaction'))
        i=j
    if not runs:return None
    # Only change if a significant verified piece contradicts the existing role.
    def same(p,q):
        if q.mode=='reaction':
            if p.mode not in ('reaction','reaction_large') or not p.camera:return False
            if _near(p.camera,q.camera):return True
            if getattr(p,'native_camera',False):
                x,y,w,h=p.camera;a,b,c,d=q.camera
                return x<=a+.025 and y<=b+.025 and x+w>=a+c-.025 and y+h>=b+d-.025 and w*h<=c*d*1.55
            return False
        return p.mode=='solo' and not p.camera and not p.preserve
    changed=[r for r in runs if sum(max(0,min(p.end,r.end)-max(p.start,r.start)) for p in plan if not same(p,r))>=max(3.,(r.end-r.start)*.20)]
    if not changed:return None
    # Retain original behavior on unverified pieces, and use exact verified runs.
    cuts=sorted({0.,duration,*[q for p in plan for q in (p.start,p.end)],*[q for r in changed for q in (r.start,r.end)]})
    out=[]
    for a,b in zip(cuts,cuts[1:]):
        if b-a<=1e-5:continue
        m=(a+b)/2;r=next((q for q in changed if q.start<=m<q.end),None)
        p=r or next((q for q in plan if q.start<=m<q.end),None)
        if p is None:return None
        if r is None and p.camera and p.mode in ('reaction','reaction_large'):
            relevant=[fs for t,rs,fs,gray in rows if p.start<=t<p.end]
            alternate=sum(max(0,min(z.end,p.end)-max(z.start,p.start)) for z in changed)
            if len(relevant)>=5 and alternate>=(p.end-p.start)*.55 and sum(any(_inside(f,p.camera) for f in fs) for fs in relevant)<=len(relevant)*.10:
                p=layout.Scene(p.start,p.end,'content',preserve=True)
        q=layout._retry_slice(p,a,b)
        if out and q.mode==out[-1].mode and q.camera==out[-1].camera and q.preserve==out[-1].preserve and q.main_crop==out[-1].main_crop and q.content_panels==out[-1].content_panels and abs(out[-1].end-q.start)<1e-5:
            prev=out[-1];off=q.start-prev.start
            out[-1]=replace(prev,end=q.end,focus=prev.focus+tuple((t+off,x) for t,x in q.focus),tracks=prev.tracks+tuple((t+off,x) for t,x in q.tracks))
        else:out.append(q)
    return out

