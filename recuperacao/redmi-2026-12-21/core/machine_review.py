"""Independent source and encoded-image review for automatic framing."""
from dataclasses import replace
import math, subprocess, time
import numpy as np

def _decode(path,start,duration,w,h,rate):
    args=['ffmpeg','-nostdin','-v','error','-threads','1','-ss',str(start),'-i',str(path),'-t',str(duration),'-an','-vf',f'fps={rate:.8f},scale={w}:{h}:flags=area,format=gray','-f','rawvideo','pipe:1']
    try:r=subprocess.run(args,capture_output=True,timeout=max(35,min(180,duration*.7)))
    except (OSError,subprocess.TimeoutExpired):return None
    n=len(r.stdout)//(w*h)
    if r.returncode or n<max(2,math.floor(duration*rate)-2):return None
    return np.frombuffer(r.stdout[:n*w*h],np.uint8).reshape(n,h,w)

def _crop(a,rect,trim=.12):
    x,y,w,h=rect
    x+=w*trim;y+=h*trim;w*=1-2*trim;h*=1-2*trim
    x0=max(0,round(x*a.shape[1]));y0=max(0,round(y*a.shape[0]))
    x1=min(a.shape[1],round((x+w)*a.shape[1]));y1=min(a.shape[0],round((y+h)*a.shape[0]))
    return a[y0:y1,x0:x1]

def _feature(a):
    # Low-frequency appearance retains real picture identity across encoding,
    # scaling, small borders and logos without relying on model confidence.
    if min(a.shape)<8:return None
    ys=np.linspace(0,a.shape[0]-1,14);xs=np.linspace(0,a.shape[1]-1,22)
    yi=ys.astype(int);xi=xs.astype(int);yf=ys-yi;xf=xs-xi
    yn=np.minimum(yi+1,a.shape[0]-1);xn=np.minimum(xi+1,a.shape[1]-1)
    f=(a[yi[:,None],xi[None,:]]*(1-yf[:,None])*(1-xf[None,:])+a[yn[:,None],xi[None,:]]*yf[:,None]*(1-xf[None,:])+a[yi[:,None],xn[None,:]]*(1-yf[:,None])*xf[None,:]+a[yn[:,None],xn[None,:]]*yf[:,None]*xf[None,:])
    f=f-f.mean();s=np.linalg.norm(f)
    if s<10*math.sqrt(f.size):return None
    return f.ravel()/s

def _fit_area(rect,w,h,panel_y,panel_height):
    x,y,bw,bh=rect
    k=min(720/(bw*w),panel_height/(bh*h))
    pw=bw*w*k;ph=bh*h*k
    return ((720-pw)/2/720,(panel_y+(panel_height-ph)/2)/1280,pw/720,ph/1280)

def _geometry(layout,sc,w,h):
    # Return the source and actual expected portrait ROI.
    if not sc.camera:
        if sc.mode=='content' and sc.preserve:
            return (0.,0.,1.,1.),_fit_area((0.,0.,1.,1.),w,h,(layout.HEIGHT-layout.BAND-900)/2,900)
        return None
    y=layout.band_position(sc)
    if y<layout.HEIGHT-layout.BAND:
        ph=layout.HEIGHT-layout.BAND-y if sc.main_first else y
        top=y+layout.BAND if sc.main_first else 0
        cropped=layout.safe_upper_camera_crop(sc,w,h,720,ph)
        if cropped:return cropped,(0,top/1280,1,ph/1280)
        return sc.camera,_fit_area(sc.camera,w,h,top,ph)
    if sc.mode=='solo':
        return sc.camera,_fit_area(sc.camera,w,h,0,layout.HEIGHT-layout.BAND)
    return None

def _similarity(a,b):
    if a is None or b is None:return None
    return float(np.dot(a,b))

def review_output(layout,source,output,start,duration,plan,w,h,cancel_event=None,*,semantic=True):
    """Independent source-to-output correspondence; reject only repeated,
    confident mismatches of an expected visible camera. Unknown stays unknown.
    """
    if not plan:return [],dict(samples=0,unknown=1,issues=0)
    active=[(i,sc,g) for i,sc in enumerate(plan) if (g:=_geometry(layout,sc,w,h))]
    if not active:return [],dict(samples=0,unknown=len(plan),issues=0)
    rate=min(1.,max(.20,360/max(duration,1)))
    src=_decode(source,start,duration,320,180,rate)
    dst=_decode(output,0,duration,180,320,rate)
    if src is None or dst is None:return [],dict(samples=0,unknown=len(active),issues=0)
    semantic_plan=None
    if semantic and all(sc.mode=='content' and not sc.camera and not sc.main_first for sc in plan):
        from . import machine_center_switch
        semantic_plan=machine_center_switch.recover(layout,source,start,duration,plan,cancel_event,frames=src,rate=rate)
    metrics={};bad=[];unknown=0;total=0
    for i,sc,(sr,dr) in active:
        if cancel_event is not None and cancel_event.is_set():raise InterruptedError('Revisão cancelada')
        lo=max(0,math.ceil((sc.start+.5)*rate));hi=min(len(src)-1,len(dst)-1,math.floor((sc.end-.5)*rate))
        if hi<lo:unknown+=1;continue
        idx=np.unique(np.round(np.linspace(lo,hi,min(9,hi-lo+1))).astype(int))
        scores=[]
        for k in idx:
            a=_feature(_crop(src[k],sr))
            if a is None:continue
            vals=[]
            # Actual render can move by a frame or two at a transition.
            for j in range(max(lo,k-1),min(hi,k+1)+1):
                for dx,dy in ((0,0),(-.012,0),(.012,0),(0,-.012),(0,.012)):
                    rect=(dr[0]+dx,dr[1]+dy,dr[2],dr[3])
                    f=_feature(_crop(dst[j],rect))
                    if f is not None:vals.append(_similarity(a,f))
            # A featureful source with a flat destination is a genuine
            # non-match, not an absent source observation.
            scores.append(max(vals) if vals else -1.)
        total+=len(scores)
        metrics[i]=[round(s,3) for s in scores]
        if len(scores)<3:unknown+=1;continue
        low=sum(s<.25 for s in scores)
        if low>=3 and low>=math.ceil(.60*len(scores)):
            bad.append(i)
    stats=dict(samples=total,unknown=unknown,issues=len(bad),scores=metrics)
    if semantic_plan:stats['semantic_plan']=semantic_plan
    return bad,stats

def safer_retry(plan,bad):
    """Retain confirmed source camera with native fit, remove accents/tracking."""
    return [replace(sc,faces=(),tracks=(),focus=(),effect='none',detail=(),preserve=True) if i in bad else sc for i,sc in enumerate(plan)]
