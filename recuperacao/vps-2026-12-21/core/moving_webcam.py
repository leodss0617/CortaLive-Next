"""Recover a verified facecam when its on-screen rectangle changes."""
import math,time

def recover(layout,source,start,duration,cameras,cancel_event):
    import cv2,numpy as np
    if duration<6:return None
    clock=time.monotonic()+55
    window=min(14.,duration)
    cameras=[tuple(map(float,c[3:7])) for c in cameras if c and len(c)>=7]
    cap=cv2.VideoCapture(str(source))
    if not cap.isOpened():return None
    def check():
        if cancel_event is not None and cancel_event.is_set():raise InterruptedError()
        return time.monotonic()<clock
    def reduced(im):
        if im is None or im.shape[0]>im.shape[1]:return None
        return cv2.cvtColor(cv2.resize(im,(320,180),interpolation=cv2.INTER_AREA),cv2.COLOR_BGR2GRAY)
    def gray(t):
        cap.set(cv2.CAP_PROP_POS_MSEC,(start+t)*1000)
        ok,im=cap.read()
        return reduced(im) if ok else None
    def seed_is_unconfirmed(t,rect):
        # A template may anchor to a person or prop in the main scene.
        # Neural faces alone do not establish a separate top-center feed:
        # require evidence of more than one persistent external bounding edge.
        from .framing_ai import MODEL, score
        if not MODEL.is_file():return False
        try:
            detector=cv2.FaceDetectorYN.create(str(MODEL),'',(320,320),.55,.3,35)
            x,y,rw,rh=rect;x0,y0,x1,y1=round(x*640),round(y*360),round((x+rw)*640),round((y+rh)*360)
            if min(x1-x0,y1-y0)<27:return True
            center_top=y<.07 and x>.15 and x+rw<.85
            face_hits=0; clean_seams=0; paired_seams=0; read=0
            for q in (.12,.28,.45,.62,.79,.91):
                if not check():return True
                cap.set(cv2.CAP_PROP_POS_MSEC,(start+t+window*q)*1000)
                ok,im=cap.read()
                if not ok:return True
                prob=score(cv2,detector,im,rect)
                if prob is None:return True
                face_hits+=prob>=.60
                g=cv2.cvtColor(cv2.resize(im,(640,360),interpolation=cv2.INTER_AREA),cv2.COLOR_BGR2GRAY).astype('int16')
                edges=[np.abs(np.diff(g[y0+6:y1-6,i-6:i+7],axis=1)).T for i in (x0,x1) if 7<i<632]
                edges.extend(np.abs(np.diff(g[i-6:i+7,x0+6:x1-6],axis=0)) for i in (y0,y1) if 7<i<352)
                if len(edges)<2:return True
                runs=[float((e>=14).mean(axis=1).max()) for e in edges]
                clean_seams+=max(runs)>=.77
                paired_seams+=sum(v>=.60 for v in runs)>=2
                read+=1
            if center_top:
                return read<6 or face_hits<2 or paired_seams<2
            return read<6 or (face_hits<2 and clean_seams<2)
        except (AttributeError,OSError,cv2.error):
            return True
    def seed(t):
        found=layout.verified_webcams(source,start+t,window,cameras,(),cancel_event,extra=True)
        if len(found)!=1 or seed_is_unconfirmed(t,found[0]):return None
        x,y,w,h=found[0]
        a,b,c,d=round(x*320),round(y*180),round((x+w)*320),round((y+h)*180)
        # Inner margin avoids using the gameplay/border as identity evidence.
        m=4
        patches=[]
        for k in (.12,.25,.38,.52,.65,.78,.90):
            f=gray(t+window*k)
            if f is not None:
                g=f[b+m:d-m,a+m:c-m].copy()
                if g.size>=500 and g.std()>=17:patches.append(g)
        # Retain only a cohesive room/scene, not an incidental face or HUD.
        if len(patches)<3:return None
        def sim(a,b):
            return float(cv2.matchTemplate(a,b,cv2.TM_CCOEFF_NORMED)[0,0])
        stable=[q for i,q in enumerate(patches) if any(i!=j and sim(q,z)>=.68 for j,z in enumerate(patches))]
        return (c-a,d-b,m,stable) if len(stable)>=3 else None
    seeds=[]
    def locate(f):
        if f is None:return ()
        best=None
        for w,h,m,patches in seeds:
            peak={}
            for g in patches:
                corr=cv2.matchTemplate(f,g,cv2.TM_CCOEFF_NORMED)
                _,score,_,xy=cv2.minMaxLoc(corr)
                if score<.63:continue
                a,b=xy
                overlap=next((z for z in peak if abs(z[0]-a)<=3 and abs(z[1]-b)<=3),None)
                peak.setdefault(overlap or xy,[]).append(score)
            for (a,b),scores in peak.items():
                if len(scores)<2 or max(scores)<.72:continue
                a=max(0,min(320-w,a-m));b=max(0,min(180-h,b-m))
                candidate=(a/320,b/180,w/320,h/180)
                if not layout._edge_present(f,candidate):continue
                quality=max(scores)+.015*len(scores)
                if best is None or quality>best[0]:best=(quality,candidate)
        return best[1] if best else ()
    try:
        for t in sorted({0.,max(0.,(duration-window)/2),max(0.,duration-window)}):
            if not check():return None
            s=seed(t)
            if s:
                seeds.append(s)
                break
        if not seeds:return None
        n=min(126,max(8,math.ceil(duration/1.3)))
        samples=[]
        for j in range(n):
            if not check():return None
            t=min(duration-.05,duration*j/(n-1))
            samples.append((t,locate(gray(t))))
        # A genuinely different feed may need an independent, face-verified anchor.
        gaps=[];i=0
        while i<len(samples):
            if samples[i][1]:i+=1;continue
            j=i+1
            while j<len(samples) and not samples[j][1]:j+=1
            if samples[j-1][0]-samples[i][0]>=7:
                gaps.append((samples[i][0],samples[j-1][0]))
            i=j
        for a,b in sorted(gaps,key=lambda g:g[1]-g[0],reverse=True)[:2]:
            if not check():return None
            s=seed(max(0,min(duration-window,(a+b-window)/2)))
            if s:seeds.append(s)
        if len(seeds)>1:
            for i,(t,c) in enumerate(samples):
                if not c:
                    if not check():return None
                    samples[i]=(t,locate(gray(t)))
        def same(a,b):
            return bool(a and b and max(abs(x-y) for x,y in zip(a,b))<=.045)
        if sum(bool(c) for _,c in samples)<len(samples)*.78:return None

        # The coarse pass confirms room and overall coverage cheaply. Re-read
        # only around observed changes/misses at 6fps so a sub-second camera
        # can survive the two-observation rule. Adjacent windows share one
        # sequential decode; never concatenate or crop a single-frame guess.
        windows=[]
        for (a,lc),(b,rc) in zip(samples,samples[1:]):
            if (not lc and not rc) or same(lc,rc):continue
            a,b=max(0.,a-.16),min(duration,b+.16)
            if windows and a<=windows[-1][1]:
                windows[-1]=(windows[-1][0],b)
            else:windows.append((a,b))
        def dense(a,b):
            cap.set(cv2.CAP_PROP_POS_MSEC,(start+a)*1000)
            rows=[];previous=-1.;next_t=a
            frame_limit=min(2400,math.ceil((b-a+.5)*max(30.,min(120.,cap.get(cv2.CAP_PROP_FPS) or 30.))))
            for _ in range(frame_limit):
                if not check() or not cap.grab():break
                t=cap.get(cv2.CAP_PROP_POS_MSEC)/1000-start
                if t<next_t-.004 or t<=previous:continue
                if t>b+.01 or t>=duration:break
                ok,f=cap.retrieve()
                if not ok:break
                rows.append((t,locate(reduced(f))))
                previous=t;next_t=t+1/6
            return rows
        reads=[]; used=0.
        for a,b in windows:
            if not check() or used+(b-a)>70:break
            used+=b-a
            rows=dense(a,b)
            if len(rows)>=3 and rows[-1][0]>=b-.25:reads.append(rows)
        if reads:
            # Don't count the same frame twice if it was already sampled by
            # the coarse pass; preserve untouched evidence outside each band.
            for rows in reads:
                left,right=rows[0][0],rows[-1][0]
                samples=[(t,c) for t,c in samples if not left-.055<=t<=right+.055]
                samples.extend(rows)
            samples.sort(key=lambda tc:tc[0])

        # A busy game flash/profile turn may defeat whole-ROI matching.
        # Keep a short gap only when the *same room* is still present at the
        # same position on every decoded observation; never hide a real switch.
        i=1
        while i<len(samples)-1:
            if samples[i][1]:i+=1;continue
            j=i+1
            while j<len(samples) and not samples[j][1]:j+=1
            if j==len(samples):break
            camera=samples[i-1][1]
            if (same(camera,samples[j][1]) and samples[j][0]-samples[i-1][0]<=2.9
                    and samples[j-1][0]-samples[i][0]<=1.35 and check()):
                anchors=[]
                for k in (i-2,i-1,j,j+1):
                    if 0<=k<len(samples) and same(camera,samples[k][1]):
                        f=gray(samples[k][0])
                        if f is not None:anchors.append(layout.inset_signature(f,camera))
                verified=[]
                for k in range(i,j):
                    if not check():break
                    f=gray(samples[k][0])
                    if f is not None and layout.same_inset_pixels(layout.inset_signature(f,camera),anchors):
                        verified.append(k)
                if len(verified)==j-i:
                    for k in verified:samples[k]=(samples[k][0],camera)
            i=j
        runs=[]
        for t,c in samples:
            if runs and (same(c,runs[-1][-1][1]) or (not c and not runs[-1][-1][1])):
                runs[-1].append((t,c))
            else:runs.append([(t,c)])
        runs=[r for r in runs if len(r)>=2 and r[-1][0]-r[0][0]>=.24]
        if not any(r[0][1] for r in runs):return None
        scenes=[]
        boundaries=[0.]
        for left,right in zip(runs,runs[1:]):
            a,lc=left[-1];b,rc=right[0]
            # Bisect using the verified webcam at its new coordinates, not
            # unrelated full-screen gameplay cuts. Time is on the 24fps grid.
            if lc and rc and b-a<=3.3:
                lo,hi=a,b
                while hi-lo>1/24 and check():
                    mid=(lo+hi)/2; c=locate(gray(mid))
                    if same(c,rc):hi=mid
                    else:lo=mid
                cut=min(b,hi)
            else:cut=(a+b)/2
            boundaries.append(round(cut*24)/24)
        boundaries.append(duration)
        for i,r in enumerate(runs):
            a,b=boundaries[i:i+2]
            if b<=a:continue
            coords=[c for _,c in r if c]
            rect=tuple(float(v) for v in np.median(coords,axis=0)) if coords else ()
            scenes.append(layout.Scene(a,b,'reaction' if rect else 'content',camera=rect,preserve=True))
        return scenes or None
    finally:cap.release()
