"""Independent source and encoded-image review for automatic framing."""
from dataclasses import replace
import math, subprocess, time, re, logging
import numpy as np

def _valid_box(box):
    return len(box)==4 and all(math.isfinite(v) for v in box) and 0<=box[0]<1 and 0<=box[1]<1 and .08<=box[2]<=.43 and .08<=box[3]<=.52 and box[0]+box[2]<=1.001 and box[1]+box[3]<=1.001

def review_source(layout,source,start,duration,plan,cameras,cancel_event=None,*,probe=None):
    """Conservatively correct a stable inset missed by primary analysis.

    Ask the existing face/edge verifier on different temporal samples.
    Never infer a webcam from only one detection or replace a manual/group
    layout. If proof conflicts, preserve the original plan, not a guess.
    """
    probe=probe or layout.verified_webcams
    hints=[tuple(x[3:7]) if len(x)>=7 else tuple(x) for x in cameras if x and len(x) in (4,7)]
    hints=[x for x in hints if _valid_box(x)]
    deadline=time.monotonic()+42;checks=changes=0;out=[]
    for sc in plan:
        if cancel_event is not None and cancel_event.is_set():raise InterruptedError('Revisão cancelada')
        missing=(sc.mode=='content' and not sc.camera and sc.preserve)
        known=(sc.mode in ('reaction','reaction_large') and bool(sc.camera) and not sc.main_first)
        span=sc.end-sc.start
        if not (missing or known) or span<18 or time.monotonic()>deadline or checks>=8:
            out.append(sc);continue
        # Bound the search; do not force a camera across unseen parts.
        n=math.ceil(span/60)
        pieces=[]
        for j in range(n):
            a=sc.start+span*j/n;b=sc.start+span*(j+1)/n
            if j: a=round(a*24)/24
            if j+1<n:b=round(b*24)/24
            length=b-a
            if cancel_event is not None and cancel_event.is_set():raise InterruptedError('Revisão cancelada')
            def original():
                return sc if n==1 else layout._retry_slice(sc,a,b)
            if length<18 or checks>=8 or time.monotonic()>deadline:
                pieces.append(original());continue
            window=min(length*.8,max(20.,length*.58))
            candidates=list(hints)+([sc.camera] if known and _valid_box(sc.camera) else [])
            first=probe(source,start+a,window,candidates,(),cancel_event);checks+=1
            if len(first)!=1 or not _valid_box(first[0]) or time.monotonic()>deadline:
                pieces.append(original());continue
            second=probe(source,start+b-window,window,candidates+[first[0]],(),cancel_event);checks+=1
            if len(second)!=1 or not _valid_box(second[0]) or not layout.same_camera(first[0],second[0]):
                pieces.append(original());continue
            if known and layout.same_camera(sc.camera,first[0]):
                pieces.append(original());continue
            pieces.append(layout.Scene(a,b,'reaction',camera=tuple(first[0]),preserve=True));changes+=1
        if not any(p.camera!=sc.camera or p.mode!=sc.mode for p in pieces):
            out.append(sc);continue
        for p in pieces:
            if out and p.mode==out[-1].mode and p.camera==out[-1].camera and p.preserve==out[-1].preserve and p.main_first==out[-1].main_first and p.detail==out[-1].detail and not p.tracks and not out[-1].tracks and not p.faces and not out[-1].faces and p.start==out[-1].end and p.effect==out[-1].effect=='none':
                out[-1]=replace(out[-1],end=p.end)
            else:out.append(p)
    return out,dict(probes=checks,corrections=changes)

def _review_rate(duration):
    # A 10-minute, 60fps source cannot be decoded in full within the review
    # budget on a 4-core VPS. Eight-second independent samples stay bounded.
    return .125 if duration>180 else min(1.,max(.20,360/max(duration,1)))

def _decode_sparse(path,start,duration,w,h,rate,cancel_event=None):
    frames=[];deadline=time.monotonic()+105
    for i in range(math.ceil(duration*rate-1e-7)):
        if cancel_event is not None and cancel_event.is_set():raise InterruptedError()
        left=deadline-time.monotonic()
        if left<=0:return None
        stamp=start+i/rate
        args=['ffmpeg','-nostdin','-v','info','-threads','2','-copyts','-ss',f'{stamp:.6f}','-i',str(path),'-an','-frames:v','1','-vf',f'scale={w}:{h}:flags=area,format=gray,showinfo','-f','rawvideo','pipe:1']
        try:r=subprocess.run(args,capture_output=True,timeout=min(10.,left))
        except (OSError,subprocess.TimeoutExpired):return None
        m=re.search(rb'pts_time:([0-9.+eE-]+)',r.stderr)
        if r.returncode or len(r.stdout)!=w*h or m is None:return None
        # Validate the actual media timestamp rather than inventing a sample
        # from a failed/incorrect seek.
        if abs(float(m[1])-stamp)>.25:return None
        frames.append(np.frombuffer(r.stdout,np.uint8).reshape(h,w))
    return np.stack(frames) if len(frames)>=2 else None

def _decode(path,start,duration,w,h,rate,cancel_event=None):
    if duration>180:
        return _decode_sparse(path,start,duration,w,h,rate,cancel_event)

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
    if sc.content_panels:
        top,main=sc.content_panels
        y=layout.band_position(sc)
        return main,_fit_area(main,w,h,y+layout.BAND,layout.HEIGHT-layout.BAND-y)
    if not sc.camera:
        if sc.mode=='content' and sc.preserve:
            region=sc.main_crop or (0.,0.,1.,1.)
            return region,_fit_area(region,w,h,(layout.HEIGHT-layout.BAND-900)/2,900)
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

def review_native_camera_bounds(layout,frames,rate,plan,cancel_event=None):
    """Independently inspect visible face bounds in original source frames.
    A true camera seam is preserved; incomplete input is never reconstructed.
    """
    if not any(getattr(sc,'native_camera',False) and sc.camera for sc in plan):return plan
    import cv2
    from .framing_ai import MODEL
    if not MODEL.is_file():return plan
    detector=cv2.FaceDetectorYN.create(str(MODEL),'',(640,360),.65,.3,40)
    samples=[]
    for sc in plan:
        if not getattr(sc,'native_camera',False) or not sc.camera or sc.end-sc.start<5:continue
        lo=max(0,math.ceil((sc.start+.5)*rate));hi=min(len(frames)-1,math.floor((sc.end-.5)*rate))
        if hi-lo<2:continue
        for k in np.unique(np.round(np.linspace(lo,hi,min(5,hi-lo+1))).astype(int)):
            if cancel_event is not None and cancel_event.is_set():raise InterruptedError()
            gray=frames[k]
            rgb=cv2.cvtColor(cv2.resize(gray,(640,360)),cv2.COLOR_GRAY2BGR)
            _,rows=detector.detect(rgb)
            faces=tuple(tuple(float(v)/q for v,q in zip(f[:4],(640,360,640,360))) for f in rows if f[-1]>=.82) if rows is not None else ()
            samples.append((k/rate,faces,gray))
    return layout.protect_camera_pixels(plan,samples)

def _protect_unverified_solo(layout,plan,w,h,decisions=()):
    # A tracked 9:16 crop of a wide source can throw away the real
    # webcam or the screen. Keep all source pixels when the independent
    # role review cannot prove that the source is actually a solo scene.
    if w<h*1.2:return plan
    out=[]
    for sc in plan:
        if sc.mode!='solo' or sc.camera or sc.preserve or sc.content_panels:
            out.append(sc);continue
        rows=[r for r in decisions if sc.start<=r[0]<sc.end]
        proven=len(rows)>=4 and sum(r[1]=='solo' for r in rows)>=math.ceil(.70*len(rows))
        out.append(sc if proven else layout.Scene(sc.start,sc.end,'content',preserve=True))
    return out

def review_output(layout,source,output,start,duration,plan,w,h,cancel_event=None):
    """Independent source-to-output correspondence; reject only repeated,
    confident mismatches of an expected visible camera. Unknown stays unknown.
    """
    if not plan:return [],dict(samples=0,unknown=1,issues=0)
    active=[(i,sc,g) for i,sc in enumerate(plan) if (g:=_geometry(layout,sc,w,h))]
    rate=_review_rate(duration)
    src=_decode(source,start,duration,640,360,rate,cancel_event)
    if src is None:
        logging.getLogger(__name__).warning("Revisão de fonte sem amostras válidas")
        safe=_protect_unverified_solo(layout,layout.validate_camera_panels(plan,[]),w,h)
        stats=dict(samples=0,unknown=max(len(active),len(plan)),issues=0)
        if safe!=plan:stats.update(semantic_plan=safe,unproven_inset=True)
        return [],stats
    from . import role_guard_new
    occupancy_rows=[]
    try:
        occupancy_rows=role_guard_new.observations(src,rate,cancel_event)
        semantic_plan=role_guard_new.correct(layout,src,rate,plan,duration,cancel_event,rows=occupancy_rows)
    except InterruptedError:
        raise
    except Exception as exc:
        logging.getLogger(__name__).warning('Revisão semântica indisponível: %s', type(exc).__name__)
        semantic_plan=None
    if semantic_plan is None and all(sc.mode=='content' and not sc.camera and not sc.main_first for sc in plan):
        from . import center_switch
        # This older specialized detector expects 320x180 coordinates.
        legacy_frames=src[:,::2,::2] if src.shape[1:]==(360,640) else src
        semantic_plan=center_switch.recover(layout,source,start,duration,plan,cancel_event,frames=legacy_frames,rate=rate)
    vacancy_adjusted=False
    if occupancy_rows:
        base=semantic_plan or plan
        guarded=layout.avoid_empty_camera(base,[(t,tuple(f[:4] for f in fs),gray) for t,_,fs,gray in occupancy_rows])
        if guarded!=base:
            vacancy_adjusted=True
            semantic_plan=guarded if guarded!=plan else None
    native_adjusted=False
    if semantic_plan is None:
        try:
            corrected=review_native_camera_bounds(layout,src,rate,plan,cancel_event)
            if corrected!=plan:
                semantic_plan=corrected;native_adjusted=True
        except InterruptedError:raise
        except Exception as exc:
            logging.getLogger(__name__).warning('Revisão de limites da câmera indisponível: %s',type(exc).__name__)
    # Corroborate each actual inset independently, including proposals from
    # the camera-switch reviewer. Use the original 640x360 sample for its
    # measured borders; a face in a full scene is not evidence of a panel.
    camera_samples=[(t,tuple(f[:4] for f in fs),src[min(len(src)-1,round(t*rate))]) for t,_,fs,gray in occupancy_rows]
    # The independent review grid is sparse. It must not reject a real
    # short dark camera solely for having too few grid samples.
    camera_samples=layout.supplement_camera_samples(source,start,plan,camera_samples,cancel_event)
    guarded_original=layout.validate_camera_panels(plan,camera_samples)
    # Bounds review uses only a small subset of source frames. Its camera
    # removal is not an independent role decision: leave that to the
    # complete source gate below, especially when a face turns away.
    if native_adjusted and semantic_plan is not None and len(semantic_plan)==len(plan):
        semantic_plan=[old if old.camera and not new.camera and checked.camera else new
                       for old,new,checked in zip(plan,semantic_plan,guarded_original)]
    candidate=semantic_plan or plan
    if semantic_plan is not None:
        camera_samples=layout.supplement_camera_samples(source,start,candidate,camera_samples,cancel_event)
    guarded_candidate=layout.validate_camera_panels(candidate,camera_samples)
    inset_rejected=(guarded_candidate!=candidate or guarded_original!=plan)
    if guarded_candidate!=candidate and semantic_plan is not None:
        # Do not override a verified/whole-source existing layout with a
        # speculative semantic camera. The original gets its own gate.
        guarded_candidate=guarded_original
    if semantic_plan is None:
        guarded_candidate=_protect_unverified_solo(layout,guarded_candidate,w,h,role_guard_new.decisions(occupancy_rows) if occupancy_rows else ())
    # The 320px role classifier can reject a visible webcam in a wide
    # desktop view. A second, native-resolution paired seam detector acts
    # only on still-unresolved whole-source spans, without guessing a camera.
    from .corner_recovery import recover_plan
    native_faces={round(t,3):tuple(f[:4] for f in fs) for t,_,fs,_ in occupancy_rows}
    native_rows=[(i/rate,native_faces.get(round(i/rate,3),()),g) for i,g in enumerate(src)]
    recovered_plan=recover_plan(layout,guarded_candidate,native_rows,w,h)
    corner_recovered=recovered_plan!=guarded_candidate
    if corner_recovered:guarded_candidate=recovered_plan
    # Four observed sides plus local face witnesses outrank a heuristic
    # corner proposal only when the exact same stationary inset is proven
    # in every temporal window of this source. Geometry correspondence
    # below still independently checks the actual encoded pixels.
    stable=layout.stabilize_framed_inset(plan,native_rows,w,h,proof_only=True)
    if stable is not None:
        guarded_candidate=stable
        native_adjusted=stable!=plan
    semantic_plan=guarded_candidate if guarded_candidate!=plan else None
    if not active:
        stats=dict(samples=0,unknown=len(plan),issues=0)
        if semantic_plan:stats['semantic_plan']=semantic_plan
        stats['source_samples']=native_rows
        if corner_recovered:stats['corner_samples']=native_rows
        if vacancy_adjusted:stats['empty_camera']=True
        if inset_rejected:stats['unproven_inset']=True
        return [],stats
    dst=_decode(output,0,duration,180,320,rate,cancel_event)
    if dst is None:
        stats=dict(samples=0,unknown=len(active),issues=0)
        if semantic_plan:stats['semantic_plan']=semantic_plan
        stats['source_samples']=native_rows
        if corner_recovered:stats['corner_samples']=native_rows
        if vacancy_adjusted:stats['empty_camera']=True
        if inset_rejected:stats['unproven_inset']=True
        return [],stats
    metrics={};bad=[];unknown=0;total=0
    local_budget={'left':40,'deadline':time.monotonic()+45,'cache':{}}
    for i,sc,(sr,dr) in active:
        if cancel_event is not None and cancel_event.is_set():raise InterruptedError('Revisão cancelada')
        lo=max(0,math.ceil((sc.start+.5)*rate));hi=min(len(src)-1,len(dst)-1,math.floor((sc.end-.5)*rate))
        idx=np.unique(np.round(np.linspace(lo,hi,min(9,hi-lo+1))).astype(int)) if hi>=lo else []
        scores=[]
        for k in idx:
            a=_feature(_crop(src[k],sr))
            if a is None:continue
            vals=[]
            # Actual render can move by a frame or two at a transition.
            for j in range(max(lo,k-(1 if rate>=.2 else 0)),min(hi,k+(1 if rate>=.2 else 0))+1):
                for dx,dy in ((0,0),(-.012,0),(.012,0),(0,-.012),(0,.012)):
                    rect=(dr[0]+dx,dr[1]+dy,dr[2],dr[3])
                    f=_feature(_crop(dst[j],rect))
                    if f is not None:vals.append(_similarity(a,f))
            # A featureful source with a flat destination is a genuine
            # non-match, not an absent source observation.
            scores.append(max(vals) if vals else -1.)
        if duration>180 and len(scores)<3:
            scores.extend(_local_compare_pairs(source,output,start,sc.start,sc.end,[k/rate for k in idx],sr,dr,cancel_event,budget=local_budget))
        total+=len(scores)
        metrics[i]=[round(s,3) for s in scores]
        if len(scores)<3:unknown+=1;continue
        low=sum(s<.25 for s in scores)
        if low>=3 and low>=math.ceil(.60*len(scores)):
            bad.append(i)
    # A valid face panel does not prove that the enlarged MAIN scene survived.
    # Reuse the same decoded frames; compare the exact source region to its
    # lower portrait panel, including the existing known-camera masking.
    main_metrics={}
    for i,sc in enumerate(plan):
        if sc.content_panels:
            y=layout.band_position(sc)
            region=sc.content_panels[0]
            dr=_fit_area(region,w,h,0,y)
        else:
            if not sc.main_crop or not sc.camera or sc.main_first or sc.mode not in ('reaction','reaction_large','content'):continue
            y=layout.band_position(sc);lower=layout.HEIGHT-layout.BAND-y
            if lower<=0:continue
            region=sc.main_crop
            dr=_fit_area(region,w,h,y+layout.BAND,lower)
        lo=max(0,math.ceil((sc.start+.5)*rate));hi=min(len(src)-1,len(dst)-1,math.floor((sc.end-.5)*rate))
        scores=[]
        idx=np.unique(np.round(np.linspace(lo,hi,min(7,hi-lo+1))).astype(int)) if hi>=lo else []
        def main_source(gray):
            raw=gray.copy()
            if layout.reaction_layer_mask(sc,w,h):
                x,y0,bw,bh=sc.camera;hh,ww=raw.shape
                import cv2
                l=max(0,round(x*ww));r=min(ww,round((x+bw)*ww));u=max(0,round(y0*hh));b=min(hh,round((y0+bh)*hh))
                if r>l and b>u:raw[u:b,l:r]=cv2.GaussianBlur(raw[u:b,l:r],(0,0),sigmaX=max(1.,65*ww/w))
            return raw
        for k in idx:
            if cancel_event is not None and cancel_event.is_set():raise InterruptedError()
            raw=main_source(src[k])
            a=_feature(_crop(raw,region))
            if a is None:continue
            vals=[]
            for j in range(max(lo,k-(1 if rate>=.2 else 0)),min(hi,k+(1 if rate>=.2 else 0))+1):
                f=_feature(_crop(dst[j],dr))
                if f is not None:vals.append(_similarity(a,f))
            scores.append(max(vals) if vals else -1.)
        if duration>180 and len(scores)<3:
            scores.extend(_local_compare_pairs(source,output,start,sc.start,sc.end,[k/rate for k in idx],region,dr,cancel_event,budget=local_budget,transform=main_source))
        main_metrics[i]=[round(v,3) for v in scores]
        if (sc.content_panels and len(scores)>=3 and sum(v>=.25 for v in scores)<2) or (len(scores)>=3 and sum(v<.25 for v in scores)>=max(3,math.ceil(.60*len(scores)))):
            if i not in bad:bad.append(i)
    stats=dict(samples=total,unknown=unknown,issues=len(bad),scores=metrics,main_scores=main_metrics)
    if semantic_plan:stats['semantic_plan']=semantic_plan
    stats['source_samples']=native_rows
    if corner_recovered:stats['corner_samples']=native_rows
    if vacancy_adjusted:stats['empty_camera']=True
    if native_adjusted:stats['native_bounds']=True
    if inset_rejected:stats['unproven_inset']=True
    return bad,stats

def safer_retry(plan,bad):
    """Retain confirmed source camera with native fit, remove accents/tracking."""
    return [replace(sc,faces=(),tracks=(),focus=(),effect='none',detail=(),preserve=True,main_crop=()) if i in bad else sc for i,sc in enumerate(plan)]

def _seek_verified_frame(path,stamp,w,h,deadline,cancel_event=None):
    if cancel_event is not None and cancel_event.is_set():raise InterruptedError()
    left=deadline-time.monotonic()
    if left<=0:return None
    args=['ffmpeg','-nostdin','-v','info','-threads','2','-copyts','-ss',f'{stamp:.6f}','-i',str(path),'-an','-frames:v','1','-vf',f'scale={w}:{h}:flags=area,format=gray,showinfo','-f','rawvideo','pipe:1']
    try:r=subprocess.run(args,capture_output=True,timeout=min(10.,left))
    except (OSError,subprocess.TimeoutExpired):return None
    m=re.search(rb'pts_time:([0-9.+eE-]+)',r.stderr)
    if r.returncode or len(r.stdout)!=w*h or m is None or abs(float(m[1])-stamp)>.25:return None
    return np.frombuffer(r.stdout,np.uint8).reshape(h,w)

def _local_compare_pairs(source,output,source_start,a,b,used,sr,dr,cancel_event=None,*,budget=None,transform=None):
    # Sparse comparison for long clips has eight-second spacing. A verified
    # short camera span needs its own actual decoded pairs, not a lower
    # threshold or three copies of the same observation.
    if b-a<2.5:return []
    if budget is None:budget={'left':40,'deadline':time.monotonic()+45,'cache':{}}
    scores=[];seen=list(used)
    for f in (.16,.33,.5,.67,.84):
        at=a+(b-a)*f
        if any(abs(at-t)<.45 for t in seen):continue
        key=round(at,5)
        if key not in budget['cache']:
            if budget['left']<=0 or time.monotonic()>=budget['deadline']:break
            budget['left']-=1
            src=_seek_verified_frame(source,source_start+at,640,360,budget['deadline'],cancel_event)
            dst=_seek_verified_frame(output,at,180,320,budget['deadline'],cancel_event)
            if src is None or dst is None:continue
            budget['cache'][key]=(src,dst)
        src,dst=budget['cache'][key]
        if transform is not None:src=transform(src)
        first=_feature(_crop(src,sr))
        if first is None:continue
        values=[]
        for dx,dy in ((0,0),(-.012,0),(.012,0),(0,-.012),(0,.012)):
            actual=_feature(_crop(dst,(dr[0]+dx,dr[1]+dy,dr[2],dr[3])))
            if actual is not None:values.append(_similarity(first,actual))
        scores.append(max(values) if values else -1.)
        seen.append(at)
    return scores
