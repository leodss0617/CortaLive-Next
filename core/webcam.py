"""Detect a stable upper-corner streamer webcam, not arbitrary gameplay faces.

Search small top-corner overlays at 2x resolution. Multiple matching frames
are required, reducing false positives from game avatars and static HUD art.
"""
from __future__ import annotations
import statistics
from pathlib import Path


def detect(source):
    try:
        import cv2
        cap=cv2.VideoCapture(str(source))
        if not cap.isOpened():
            return None
        cascade=cv2.CascadeClassifier(cv2.data.haarcascades+'haarcascade_frontalface_default.xml')
        if cascade.empty():
            cap.release();return None
        hits=[]
        for sec in (1,3,5,8,12):
            cap.set(cv2.CAP_PROP_POS_MSEC,sec*1000)
            ok,frame=cap.read()
            if not ok:
                continue
            h,w=frame.shape[:2]
            if w/h<1.25:
                continue
            if w>960:
                frame=cv2.resize(frame,(960,round(h*960/w)),interpolation=cv2.INTER_AREA)
            h,w=frame.shape[:2]
            for side in ('left','right'):
                left=0 if side=='left' else int(w*.58)
                right=int(w*.42) if side=='left' else w
                roi=frame[:int(h*.55),left:right]
                if roi.size==0:
                    continue
                roi=cv2.resize(roi,None,fx=2,fy=2,interpolation=cv2.INTER_CUBIC)
                gray=cv2.equalizeHist(cv2.cvtColor(roi,cv2.COLOR_BGR2GRAY))
                faces=cascade.detectMultiScale(gray,scaleFactor=1.08,minNeighbors=3,minSize=(24,24))
                for x,y,fw,fh in faces:
                    cx=(left+(x+fw*.5)/2)/w
                    cy=((y+fh*.5)/2)/h
                    relative=fw/(2*w)
                    if cy>.44 or relative<.018 or relative>.13:
                        continue
                    if (side=='left' and cx>.36) or (side=='right' and cx<.64):
                        continue
                    hits.append((side,cx,cy,sec))
        cap.release()
        candidates=[]
        for hit in hits:
            peers=[other for other in hits
                   if other[0]==hit[0] and abs(other[1]-hit[1])<.035 and abs(other[2]-hit[2])<.045]
            unique=len({other[3] for other in peers})
            if unique>=3:
                candidates.append((unique,hit[0],statistics.median(p[1] for p in peers),
                                   statistics.median(p[2] for p in peers)))
        if not candidates:
            return None
        count,side,cx,cy=max(candidates,key=lambda x:x[0])
        return side,round(cx,3),round(cy,3)
    except Exception:
        return None