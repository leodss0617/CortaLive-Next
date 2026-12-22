"""Bounded, current-clip proof for a stable inset in a long video."""
import math,time

def recover(layout,source,start,duration,cameras,cancel_event):
    import cv2
    if duration<160:return None
    rects=[tuple(map(float,x[3:7])) for x in cameras if x and len(x)>=7]
    if not rects or not all(layout.same_camera(rects[0],r) for r in rects):return None
    deadline=time.monotonic()+47
    def alive():
        if cancel_event is not None and cancel_event.is_set():raise InterruptedError()
        return time.monotonic()<deadline
    # One genuinely moving real-face rectangle, verified at the start
    # of the current clip, seeds later *local* checks at the same pixels.
    seed=layout.verified_webcams(source,start,14,rects,(),cancel_event,extra=True)
    if len(seed)!=1 or not layout.same_camera(rects[0],seed[0]):return None
    camera=seed[0]
    from .camera_single import resolve_haar_cascade
    path=resolve_haar_cascade(cv2)
    if not path:return None
    face=cv2.CascadeClassifier(path);profile=layout.profile_detector(cv2,path)
    if face.empty():return None
    cap=cv2.VideoCapture(str(source))
    if not cap.isOpened():return None
    def gray(t):
        cap.set(cv2.CAP_PROP_POS_MSEC,(start+t)*1000)
        ok,img=cap.read()
        if not ok or img.shape[0]>img.shape[1]:return None
        return cv2.cvtColor(cv2.resize(img,(640,360),interpolation=cv2.INTER_AREA),cv2.COLOR_BGR2GRAY)
    try:
        refs=[]
        for t in (1.,3.,5.,7.,9.,11.,13.):
            if not alive():return None
            g=gray(t)
            if g is not None and layout._edge_present(g,camera):
                refs.append(layout.inset_signature(g,camera))
        if len(refs)<4:return None
        def evidence(t):
            g=gray(t)
            if g is None:return None,False
            same=layout.same_inset_pixels(layout.inset_signature(g,camera),refs)
            if not same:
                return layout.isolated_verified_inset(g,camera),False
            if not layout._edge_present(g,camera):return True,False
            a,b,w,h=camera
            roi=g[round(b*360):round((b+h)*360),round(a*640):round((a+w)*640)]
            if roi.size<500:return True,False
            zoom=cv2.resize(roi,None,fx=2.0,fy=2.0)
            present=any(.075<=w/zoom.shape[1]<=.84 and h/zoom.shape[0]>=.13
                        for _,_,w,h in layout.find_faces(zoom,face,profile,3))
            return True,present
        n=min(23,max(16,math.ceil(duration/13)+1))
        obs=[]; independent=[]
        for i in range(n):
            if not alive():return None
            t=min(duration-.10,duration*i/(n-1))
            same,present=evidence(t)
            if present and t>=duration*.22:
                independent.append(t)
            obs.append((t,same))
        if len(independent)<3 or max(independent)-min(independent)<duration*.24:return None
        def matches(t):
            g=gray(t)
            return None if g is None else (layout.same_inset_pixels(layout.inset_signature(g,camera),refs)
                    or layout.isolated_verified_inset(g,camera))
        if not obs[0][1] or sum(v is True for _,v in obs)<n*.78:return None
        # This fast path is deliberately narrow: a single stable confirmed
        # room, optionally followed by fallback after the camera disappears.
        # Multiple on/off runs or a different verified position go to the
        # existing moving-camera detector rather than forcing a static crop.
        missing=next((i for i,(_,v) in enumerate(obs) if v is not True),len(obs))
        if missing==len(obs):
            return [layout.Scene(0,duration,'reaction',camera=camera,preserve=True)]
        if any(v is True for _,v in obs[missing+1:]) or missing<2:return None
        lo=obs[missing-1][0];hi=obs[missing][0]
        while hi-lo>.22 and alive():
            mid=(lo+hi)/2
            if matches(mid) is True:lo=mid
            else:hi=mid
        at=math.floor(lo*24)/24
        if at<duration*.68:return None
        return [layout.Scene(0,at,'reaction',camera=camera,preserve=True),
                layout.Scene(at,duration,'content',preserve=True)]
    finally:cap.release()


def verify_conflict(layout, source, start, scene, stable, cancel_event):
    from .framing_ai import verifies_stable_over_conflict
    return verifies_stable_over_conflict(layout,source,start,scene,stable,cancel_event)
