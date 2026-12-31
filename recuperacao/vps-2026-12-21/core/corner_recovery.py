"""Native, repeated paired-edge evidence for a small corner webcam."""
import math
import numpy as np

def _sample(rows):
    rows=[r for r in rows if r[2] is not None and r[2].shape==(360,640)]
    rows=sorted({round(t,3):(t,fs,g) for t,fs,g in rows}.values(),key=lambda r:r[0])
    if len(rows)>9:rows=[rows[i] for i in np.unique(np.round(np.linspace(0,len(rows)-1,9)).astype(int))]
    return rows

def prove(box,rows,edge,face):
    rows=_sample(rows)
    if len(rows)<3 or rows[-1][0]-rows[0][0]<2:return False
    x,y,w,h=box
    if not (.14<=w<=.38 and .14<=h<=.38 and .85<=w/h<=1.18):return False
    if not ((x<=.012 or x+w>=.988) and (y<=.012 or y+h>=.988)):return False
    e=(2 if x<=.012 else 0,3 if y<=.012 else 1)
    s=[sum(bool(edge(g,box,i)) for _,_,g in rows) for i in e]
    q=[sum(bool(edge(g,box,i,soft=True)) for _,_,g in rows) for i in e]
    if min(q)<math.ceil(.70*len(rows)) or max(s)<max(2,math.ceil(.33*len(rows))):return False
    return sum(bool(face(g,box,.80)) for _,_,g in rows)>=max(2,math.ceil(.66*len(rows)))

def candidates(rows):
    rows=_sample(rows)
    if len(rows)<3:return []
    stack=np.stack([g for _,_,g in rows]).astype(np.float32)
    out=[]
    for right in (False,True):
        for bottom in (False,True):
            a=stack[:,::-1,:] if bottom else stack
            if right:a=a[:,:,::-1]
            dx=np.abs(np.diff(a,axis=2));dy=np.abs(np.diff(a,axis=1))
            # Independent fixed short edge strips; score recurrent edge support,
            # then verify the full hypothesized boundary in the original images.
            vx=np.median((dx[:,8:74,:]>=12).mean(1),axis=0)
            hy=np.median((dy[:,:,8:125]>=12).mean(2),axis=0)
            def peaks(v,l,r):
                vals=[]
                for i in sorted(range(l,r),key=lambda i:-v[i]):
                    if v[i]<.24:break
                    if all(abs(i-j)>2 for j in vals):vals.append(i)
                    if len(vals)>=10:break
                return vals
            for j in peaks(hy,50,137):
                for i in peaks(vx,89,243):
                    w=(i+1)/640;h=(j+1)/360
                    if not .85<=w/h<=1.18:continue
                    box=(1-w if right else 0.,1-h if bottom else 0.,w,h)
                    # Prefer a full-length edge and a roughly 16:9 inset, not
                    # a stronger internal window stripe. No guessed coordinates.
                    dv=np.median((dx[:,4:j-3,i]>=10).mean(1))
                    dh=np.median((dy[:,j,4:i-3]>=10).mean(1))
                    score=float(dv+dh-2.4*abs(w-h))
                    out.append((score,box))
    return [b for _,b in sorted(out,key=lambda x:-x[0])[:32]]

def recover(rows,edge,face):
    for box in candidates(rows):
        if prove(box,rows,edge,face):return box
    return ()

def recover_plan(layout,plan,rows,w,h):
    if w<h*1.2:return plan
    import cv2
    from .framing_ai import MODEL
    if not MODEL.is_file():return plan
    detector=cv2.FaceDetectorYN.create(str(MODEL),'',(640,360),.65,.3,40)
    def face(g,b,c):
        x,y,w,h=b
        roi=g[round(y*360):round((y+h)*360),round(x*640):round((x+w)*640)]
        if min(roi.shape)<18:return False
        _,f=detector.detect(cv2.cvtColor(cv2.resize(roi,(640,360)),cv2.COLOR_GRAY2BGR))
        return f is not None and any(z[-1]>=c and .045*640<=z[2]<=.88*640 and .12*360<=z[3]<=1.1*360 and 0<=z[0]+z[2]/2<=640 and 0<=z[1]+z[3]/2<=360 for z in f)
    out=[]
    for sc in plan:
        if sc.camera or sc.content_panels or sc.mode!='content' or not sc.preserve or sc.main_first or sc.effect!='none' or sc.end-sc.start<5:
            out.append(sc);continue
        n=max(1,math.ceil((sc.end-sc.start)/40.))
        parts=[]
        for k in range(n):
            a=sc.start+(sc.end-sc.start)*k/n;b=sc.start+(sc.end-sc.start)*(k+1)/n
            local=[r for r in rows if a<=r[0]<b]
            box=recover(local,layout._camera_edge_proven,face)
            parts.append(layout.Scene(a,b,'reaction',camera=box,preserve=True,native_camera=True) if box else layout._retry_slice(sc,a,b))
        out.extend(parts if any(p.camera for p in parts) else [sc])
    return out
