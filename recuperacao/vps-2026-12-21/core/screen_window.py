"""Conservative detection of a separate framed screen next to a proven webcam."""
import math
import numpy as np
import cv2

def _edges(profile,start,end):
    ranked=sorted(range(max(0,start),min(len(profile),end)),key=lambda i:float(profile[i]),reverse=True)
    out=[]
    for i in ranked:
        if profile[i]<12:break
        if any(abs(i-j)<3 for j in out):continue
        out.append(i)
        if len(out)>=8:break
    return out

def _side(vx,hy,l,t,r,b):
    # Four full-length seams, each stable independently; internal text lines
    # cannot provide only one or two of the four required edges.
    pieces=[vx[:,t:b,max(0,l-1):l+2].max(2),vx[:,t:b,max(0,r-1):r+2].max(2),
            hy[:,max(0,t-1):t+2,l:r].max(1),hy[:,max(0,b-1):b+2,l:r].max(1)]
    evidence=[]
    for q in pieces:
        means=q.mean(1);support=(q>=12).mean(1)
        if np.mean((means>=17)&(support>=.62))<.75:return None
        evidence.append(float(np.median(means)))
    return sum(evidence)

def _motion_ok(f,l,t,r,b,camera,faces):
    # Reject any substantial non-camera subject/action outside the screen.
    h,w=f.shape[1:];x,y,cw,ch=camera
    outside=np.ones((h,w),bool);outside[max(0,t-3):min(h,b+4),max(0,l-3):min(w,r+4)]=False
    outside[max(0,int(y*h)-5):min(h,math.ceil((y+ch)*h)+5),max(0,int(x*w)-5):min(w,math.ceil((x+cw)*w)+5)]=False
    for fs in faces:
        for fc in fs:
            if len(fc)<4:continue
            xx,yy,fw,fh=fc[:4];px=int((xx+fw/2)*w);py=int((yy+fh/2)*h)
            if fw>=.045 and fh>=.07 and 0<=px<w and 0<=py<h and outside[py,px]:return False
    deltas=np.diff(f.astype('float32'),axis=0)
    overlays={}
    for i,delta in enumerate(deltas):
        z=((np.abs(delta)>24)&outside).astype('uint8')
        clean=cv2.morphologyEx(z,cv2.MORPH_OPEN,np.ones((3,3),np.uint8))
        n,_,stats,_=cv2.connectedComponentsWithStats(clean)
        large=[q for q in stats[1:] if q[4]>230]
        if not large:
            if z.sum()>h*w*.05:return False
            continue
        # Repeated animated graphics below the framed window are common.
        # Do NOT suppress an arbitrary lower third: require limited geometry
        # and a second opposite transition in the same pixels.
        x0=min(q[0] for q in large);y0=min(q[1] for q in large)
        x1=max(q[0]+q[2] for q in large);y1=max(q[1]+q[3] for q in large)
        if y0<b+2 or y1-y0>.14*h or x1-x0>.27*w or not .25*w<=(x0+x1)/2<=.75*w:return False
        overlays[i]=(max(0,x0-3),max(0,y0-3),min(w,x1+3),min(h,y1+3))
    for i,(x0,y0,x1,y1) in overlays.items():
        proven=False
        for j,(a0,b0,a1,b1) in overlays.items():
            if i==j:continue
            if min(x1,a1)-max(x0,a0)<.45*min(x1-x0,a1-a0) or min(y1,b1)-max(y0,b0)<.6*min(y1-y0,b1-b0):continue
            l0=min(x0,a0);r0=max(x1,a1);t0=min(y0,b0);z0=max(y1,b1)
            da=deltas[i,t0:z0,l0:r0].flatten();db=deltas[j,t0:z0,l0:r0].flatten()
            if da.std()>8 and db.std()>8 and np.corrcoef(da,db)[0,1]<-.42:
                proven=True;break
        if not proven:return False
        residual=(np.abs(deltas[i])>24)&outside
        residual[y0:y1,x0:x1]=False
        if residual.sum()>h*w*.04:return False
    return True

def window(rows,start,end,camera,*,motion_rejected=None,expected=(),extra_faces=()):
    if len(camera)!=4:return ()
    x,y,cw,ch=camera
    if not (.11<=cw<=.36 and .12<=ch<=.52):return ()
    if x>=.50:
        reflected=[] if motion_rejected is not None else None
        mirror=lambda r:(1-r[0]-r[2],r[1],r[2],r[3])
        result=window([(t,tuple((1-f[0]-f[2],f[1],*f[2:]) for f in fs),g[:,::-1]) for t,fs,g in rows],start,end,(1-x-cw,y,cw,ch),motion_rejected=reflected,expected=tuple(mirror(r) for r in expected),extra_faces=tuple(tuple((1-f[0]-f[2],f[1],*f[2:]) for f in fs) for fs in extra_faces))
        if reflected:motion_rejected.extend(mirror(r) for r in reflected)
        return (1-result[0]-result[2],result[1],result[2],result[3]) if result else ()
    if x+cw>.45:return ()
    samples=[(tt,fs,cv2.resize(g,(320,180),interpolation=cv2.INTER_AREA) if g.shape!=(180,320) else g) for tt,fs,g in rows if start<=tt<end and getattr(g,'ndim',0)==2]
    if len(samples)<4:return ()
    times=[q[0] for q in samples]
    if times[0]-start>5.6 or end-times[-1]>5.6 or any(b<=a or b-a>6. for a,b in zip(times,times[1:])):return ()
    f=np.stack([g for _,_,g in samples]).astype('int16');h,w=180,320
    vx=np.abs(np.diff(f,axis=2));hy=np.abs(np.diff(f,axis=1))
    v=np.median(vx[:,42:138,:].mean(1),axis=0);u=np.median(hy[:,:,110:284].mean(2),axis=0)
    left=_edges(v,max(round(.22*w),round((x+cw)*w)),round(.52*w));right=_edges(v,round(.72*w),w-2)
    top=_edges(u,round(.05*h),round(.35*h));bottom=_edges(u,round(.60*h),h-2)
    candidates=[]
    for l in left:
        for r in right:
            ww=r-l
            if not .45*w<=ww<=.77*w:continue
            for t in top:
                for b in bottom:
                    hh=b-t;aspect=ww/hh
                    if not .48*h<=hh<=.82*h or not 1.56<=aspect<=1.98:continue
                    # Prefer wide screen-space rectangle, not an interior
                    # application column: ratio and whole-edge evidence.
                    candidates.append((float(v[l]+v[r]+u[t]+u[b])+30*(ww*hh/(w*h))-30*abs(aspect-16/9),l,t,r,b))
    good=[]
    for _,l,t,r,b in sorted(candidates,reverse=True)[:40]:
        score=_side(vx,hy,l,t,r,b)
        if score is None:continue
        # This particular detector requires a sustained luminous desktop/document
        # window. Dark or ambiguous scenes retain the other composition paths.
        if np.mean((f[:,t:b,l:r]>150).mean((1,2))>=.22)<.75:continue
        ll=max(0,l-3);tt=max(0,t-3);rr=min(w,r+4);bb=min(h,b+4)
        if l/w<x+cw-.004:continue
        rect=(ll/w,tt/h,(rr-ll)/w,(bb-tt)/h)
        if expected and not any(max(abs(a-b) for a,b in zip(rect,old))<=.02 for old in expected):continue
        if not _motion_ok(f,ll,tt,rr,bb,camera,[fs for _,fs,_ in samples]+list(extra_faces)):
            if motion_rejected is not None:motion_rejected.append(rect)
            continue
        good.append(((rr-ll)*(bb-tt),score,ll,tt,rr,bb))
    if not good:return ()
    _,_,l,t,r,b=max(good)
    return l/w,t/h,(r-l)/w,(b-t)/h

def dense_recheck(source,source_start,start,end,camera,rejected,sparse_rows,cancel_event=None):
    """Recheck only an independently edged window rejected by sparse motion.
    Denser evidence may establish inverse footer transitions, never waive vetoes.
    Limit each resample to one minute and keep sparse face witnesses.
    """
    import subprocess
    if not rejected or not 12<=end-start<=60:return ()
    if cancel_event is not None and cancel_event.is_set():raise InterruptedError()
    try:
        done=subprocess.run(['ffmpeg','-nostdin','-v','error','-threads','1',
            '-ss',str(source_start+start),'-i',str(source),'-t',str(end-start),
            '-filter_threads','1','-vf','fps=1,scale=320:180,format=gray',
            '-an','-f','rawvideo','pipe:1'],capture_output=True,timeout=35,check=True)
    except (OSError,subprocess.SubprocessError):return ()
    if cancel_event is not None and cancel_event.is_set():raise InterruptedError()
    n=len(done.stdout)//57600
    if len(done.stdout)!=n*57600 or abs(n-(end-start))>1.1:return ()
    frames=np.frombuffer(done.stdout,dtype=np.uint8).reshape(n,180,320)
    rows=[(start+i+.5,(),g) for i,g in enumerate(frames) if start+i+.5<end]
    if not rows or end-rows[-1][0]>1.5:return ()
    faces=[fs for t,fs,_ in sparse_rows if start<=t<end]
    return window(rows,start,end,camera,expected=tuple(rejected),extra_faces=faces)
