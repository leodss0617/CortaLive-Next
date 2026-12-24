#!/opt/cortalive/current/.venv/bin/python
"""Low-priority read-only visual audit of completed clips. No audio or originals changed."""
import os,sqlite3,json,time,tempfile
from pathlib import Path
import cv2,numpy as np
HOME=Path('/var/lib/cortalive'); OUT=Path('/var/lib/cortalive-watch/visual-audit')
OUT.mkdir(mode=0o750,parents=True,exist_ok=True)
cv2.setNumThreads(1)
db=sqlite3.connect((HOME/'next.sqlite3').resolve().as_uri()+'?mode=ro',uri=True,timeout=3)
rows=db.execute("SELECT id,filename,source_name,duration,created FROM clips ORDER BY created DESC LIMIT 3").fetchall();db.close()
entries=[]
for cid,name,channel,duration,created in rows:
    if not isinstance(cid,str) or len(cid)!=32 or any(x not in '0123456789abcdef' for x in cid):continue
    f=HOME/'clips'/Path(name).name
    if not f.is_file() or f.stat().st_size<1024 or duration<=0:continue
    dst=OUT/(cid+'.jpg')
    times=[round(duration*q,2) for q in (.08,.25,.42,.58,.75,.92)]
    if not dst.exists():
        cap=cv2.VideoCapture(str(f));frames=[]
        try:
            for t in times:
                cap.set(cv2.CAP_PROP_POS_MSEC,t*1000);ok,im=cap.read()
                if not ok:break
                if im.shape[1] > im.shape[0]:break
                im=cv2.resize(im,(216,384),interpolation=cv2.INTER_AREA)
                cv2.putText(im,f'{t:.0f}s',(6,20),cv2.FONT_HERSHEY_SIMPLEX,.55,(0,255,255),1,cv2.LINE_AA)
                frames.append(im)
        finally:cap.release()
        if len(frames)!=6:continue
        img=np.vstack([np.hstack(frames[:3]),np.hstack(frames[3:])])
        tmp=OUT/(cid+'.tmp.jpg')
        if not cv2.imwrite(str(tmp),img,[cv2.IMWRITE_JPEG_QUALITY,80]):continue
        os.replace(tmp,dst)
    entries.append(dict(id=cid,streamer=channel,created=created,duration=duration,times=times,file=dst.name))
tmp=OUT/'manifest.tmp';tmp.write_text(json.dumps(dict(at=time.time(),clips=entries),ensure_ascii=False));os.replace(tmp,OUT/'manifest.json')
# Bounded generated contact sheets; never remove a user clip.
keep={x['file'] for x in entries}
for p in sorted(OUT.glob('*.jpg'),key=lambda p:p.stat().st_mtime,reverse=True)[6:]:
    if p.name not in keep and len(p.stem)==32 and all(x in '0123456789abcdef' for x in p.stem):p.unlink()

