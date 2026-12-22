"""Local neural evidence for resolving competing webcam regions."""
import time
from pathlib import Path

MODEL = Path('/opt/cortalive/models/yunet/yunet-2023mar.onnx')

def score(cv2, detector, frame, rect):
    x,y,w,h=rect
    H,W=frame.shape[:2]
    roi=frame[max(0,round(y*H)):min(H,round((y+h)*H)),
              max(0,round(x*W)):min(W,round((x+w)*W))]
    if roi.size<2500:return None
    rh,rw=roi.shape[:2]
    scale=min(470/max(rh,rw),1.5)
    z=cv2.resize(roi,(max(1,round(rw*scale)),max(1,round(rh*scale))),
                 interpolation=cv2.INTER_AREA if scale<1 else cv2.INTER_LINEAR)
    detector.setInputSize((z.shape[1],z.shape[0]))
    _, rows=detector.detect(z)
    return max((float(row[-1]) for row in rows),default=0.) if rows is not None else 0.

def verifies_stable_over_conflict(layout,source,start,scene,stable,cancel_event):
    """Require independent neural and inset evidence; uncertainty preserves existing layout."""
    import cv2
    if not 3<=scene.end-scene.start<=45 or not scene.camera or not MODEL.is_file():return False
    a,b,w,h=stable
    x,y,v,u=scene.camera
    inter=max(0,min(x+v,a+w)-max(x,a))*max(0,min(y+u,b+h)-max(y,b))
    if inter>min(w*h,v*u)*.10:return False
    deadline=time.monotonic()+18
    cap=cv2.VideoCapture(str(source))
    try:
        if not cap.isOpened():return False
        detector=cv2.FaceDetectorYN.create(str(MODEL),'',(320,320),.62,.3,100)
        positives=0
        for q in (.10,.23,.36,.50,.63,.76,.89):
            if cancel_event is not None and cancel_event.is_set():raise InterruptedError()
            if time.monotonic()>=deadline:return False
            t=scene.start+q*(scene.end-scene.start)
            cap.set(cv2.CAP_PROP_POS_MSEC,(start+t)*1000.)
            ok,img=cap.read()
            if not ok or img.shape[0]>=img.shape[1]:return False
            other=score(cv2,detector,img,scene.camera)
            if other is None or other>=.62:return False
            real=score(cv2,detector,img,stable)
            gray=cv2.cvtColor(cv2.resize(img,(640,360),interpolation=cv2.INTER_AREA),cv2.COLOR_BGR2GRAY)
            positives+=bool(real is not None and real>=.87 and layout._edge_present(gray,stable))
        return positives>=6 and time.monotonic()<deadline
    except (cv2.error,AttributeError,OSError):
        return False
    finally:
        cap.release()

def correct_obvious_role_conflict(layout, source, start, duration, plan, cameras, cancel_event):
    """Conservative automatic repair backed by the original clip, not by captions."""
    import cv2
    if not MODEL.is_file() or not plan or any(s.main_first or s.effect != 'none' for s in plan):
        return None
    candidates=[tuple(c[3:7]) for c in cameras if c and len(c)>=7]
    solo_candidate=(8<=duration<=130 and len(plan)==1 and plan[0].mode=='reaction'
                    and len(plan[0].camera)==4)
    cameras_in_plan=[s for s in plan if s.camera]
    long=(160<=duration<=330 and 1<=len(cameras_in_plan)<=4 and 3<=len(plan)<=9
          and all(s.mode in ('content','reaction') for s in plan)
          and sum(s.end-s.start for s in plan if not s.camera)>=duration*.68
          and len(candidates)>=1 and all(layout.same_camera(candidates[0],r) for r in candidates))
    if long:
        a,b,w,h=candidates[0]
        long=(.18<=w<=.31 and .16<=h<=.31 and .025<=w*h<=.085
              and .20<=b<=.61 and .62>=b+h/2 and (a<.035 or a+w>.965)
              and all(not layout.same_camera(s.camera,candidates[0]) and .8<=s.end-s.start<=36
                      and abs(s.camera[1]-b)>=.18 for s in cameras_in_plan)
              and all(layout.same_camera(s.camera,cameras_in_plan[0].camera) for s in cameras_in_plan))
    if not (solo_candidate or long):return None
    if cancel_event is not None and cancel_event.is_set():raise InterruptedError()

    deadline=time.monotonic()+18
    cap=cv2.VideoCapture(str(source))
    try:
        if not cap.isOpened():return None
        detector=cv2.FaceDetectorYN.create(str(MODEL),'',(320,320),.62,.3,40)
        def read(t):
            if cancel_event is not None and cancel_event.is_set():raise InterruptedError()
            if time.monotonic()>=deadline:return None
            cap.set(cv2.CAP_PROP_POS_MSEC,(start+t)*1000.)
            ok,f=cap.read()
            return f if ok and f.shape[1]>=f.shape[0]*1.4 else None
        def faces(f):
            p=cv2.resize(f,(640,360),interpolation=cv2.INTER_AREA)
            detector.setInputSize((640,360)); _,rows=detector.detect(p)
            return [] if rows is None else [(r[0]/640,r[1]/360,r[2]/640,r[3]/360,float(r[-1])) for r in rows]
        if long:
            stable=candidates[0]; a,b,w,h=stable
            obs={round(2+(duration-4)*i/18,3):None for i in range(19)}
            for scene in cameras_in_plan:
                for q in (.13,.37,.63,.87):
                    obs[round(scene.start+q*(scene.end-scene.start),3)]=scene.camera
            strong=0
            for t,conflict in sorted(obs.items()):
                f=read(t)
                if f is None:return None
                seen=score(cv2,detector,f,stable)
                g=cv2.cvtColor(cv2.resize(f,(640,360),interpolation=cv2.INTER_AREA),cv2.COLOR_BGR2GRAY)
                if seen is None or seen<.86 or not layout._edge_present(g,stable):return None
                strong+=seen>=.90
                if conflict:
                    other=score(cv2,detector,f,conflict)
                    if other is None or other>=.62:return None
                # A real second camera can be small. Guard both flanks,
                # including a second crop on the same side of the source.
                for x,y,fw,fh,conf in faces(f):
                    cx,cy=x+fw/2,y+fh/2
                    if a<=cx<=a+w and b<=cy<=b+h:continue
                    if ((conf>=.86 and fh>=.23) or
                        (conf>=.84 and fh>=.095 and (cx<=.29 or cx>=.71))):
                        return None
            if strong<len(obs)*.90 or time.monotonic()>=deadline:return None
            return [layout.Scene(0,duration,'reaction',camera=stable,preserve=True)]
        old=plan[0].camera; a,b,w,h=old
        if a<.6 or b<.5:return None  # only a false lower-right panel; other ambiguous scenes stay unchanged
        short=duration<=30
        marks=[duration*q for q in (.0833,.2083,.3333,.4583,.5833,.7083,.875)] if short else [
            2+(duration-4)*i/22 for i in range(23)]
        focus=[]; weak_conflicts=0
        for t in marks:
            f=read(t)
            if f is None:return None
            other=score(cv2,detector,f,old)
            if other is None or other>=(.62 if short else .80):return None
            found=[(x,y,fw,fh,conf) for x,y,fw,fh,conf in faces(f) if conf>=.82]
            if len(found)>1:return None
            if not found:
                if other>=.62:return None
                continue
            x,y,fw,fh,conf=found[0]; cx=x+fw/2
            valid=(.30<=cx<=.73 and .09<=fw<=.24 and .22<=fh<=.55 and conf>=.88)
            if other>=.62:
                weak_conflicts+=1
                if not valid or conf-other<.10 or weak_conflicts>1:return None
            if not valid:
                if short:return None
                continue
            focus.append((float(t),float(cx)))
        if time.monotonic()>=deadline:return None
        if short:
            if len(focus)<6:return None
            # Fill only horizontally; retain scene height and cap movement of the crop in the graph.
            return [layout.Scene(0,duration,'solo',focus=tuple(focus))]
        if len(focus)<17 or focus[-1][0]-focus[0][0]<duration*.78:return None
        # Across a long clip, do not fake face positions through absences.
        return [layout.Scene(0,duration,'content',preserve=True)]
    except InterruptedError:
        raise
    except (cv2.error,AttributeError,OSError,TypeError,ValueError):
        return None
    finally:
        cap.release()

