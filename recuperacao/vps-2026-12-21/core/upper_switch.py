"""Conservative locally verified transitions between opposite upper insets."""
import math, subprocess, time

def recover(layout, source, start, duration, cameras=(), cancel_event=None):
    if not 16 <= duration <= 300:return None
    import numpy as np
    deadline=time.monotonic()+75
    def alive():
        if cancel_event is not None and cancel_event.is_set():raise InterruptedError()
        return time.monotonic()<deadline
    end=duration-8
    starts=sorted({0.,end,end/2,max(0.,end-1.),end*.25,end*.75})
    hints=[tuple(c[3:7]) for c in cameras if c and len(c)>=7]
    cams={}
    for at in starts:
        if len(cams)==2:break
        if not alive():return None
        found=layout.verified_webcams(source,start+at,8,hints,(),cancel_event,extra=True)
        if len(found)!=1:continue
        x,y,w,h=found[0]
        if y>.02 or not (.25<=w<=.46 and .20<=h<=.48):continue
        key='left' if x<=.02 else 'right' if x+w>=.98 else None
        if key and key not in cams:cams[key]=found[0]
    if len(cams)!=2:return None
    w,h,fps=320,180,3
    args=['ffmpeg','-v','error','-nostdin','-threads','1','-ss',f'{start:.6f}','-i',str(source),'-t',f'{duration:.6f}','-an',
          '-vf',f'fps={fps},scale={w}:{h}:flags=area,format=gray','-c:v','rawvideo','-threads','1','-f','rawvideo','-']
    if not alive():return None
    try:r=subprocess.run(args,capture_output=True,timeout=min(45,max(1,deadline-time.monotonic())))
    except (OSError,subprocess.TimeoutExpired):return None
    if not alive() or r.returncode or len(r.stdout)%(w*h):return None
    a=np.frombuffer(r.stdout,np.uint8).reshape(-1,h,w)
    if len(a)<math.floor(duration*fps)-2:return None
    regions={}
    for key,(x,y,cw,ch) in cams.items():
        x0,x1=round(x*w),round((x+cw)*w); y0,y1=round(y*h),round((y+ch)*h)
        side=x1 if key=='left' else x0
        regions[key]=(x0,x1,y0,y1,side)
    def edge(f,rect):
        x0,x1,y0,y1,side=rect
        vertical=np.abs(np.diff(f[y0+5:y1-5,side-3:side+4],axis=1)).T
        horizontal=np.abs(np.diff(f[y1-3:y1+4,x0+5:x1-5],axis=0))
        return max(float((e>=15).mean(axis=1).max()) for e in (vertical,horizontal))
    runs=[]
    for j,frame in enumerate(a):
        if j%24==0 and not alive():return None
        q=frame.astype(np.int16)
        seen=[key for key,rect in regions.items() if edge(q,rect)>=.66]
        if len(seen)>1:return None
        key=seen[0] if seen else None
        if not runs or runs[-1][0]!=key:runs.append([key,j,j+1])
        else:runs[-1][2]=j+1
    # Ignore isolated edge flashes; preserve the source through uncertainty.
    changed=[]
    for key,left,right in runs:
        if right-left<2:key=None
        if changed and changed[-1][0]==key:changed[-1][2]=right
        else:changed.append([key,left,right])
    if any(sum(right-left for k,left,right in changed if k==key)<6 for key in cams) or len(changed)>18:return None
    return [layout.Scene(left/fps,duration if i==len(changed)-1 else right/fps,'reaction' if key else 'content',
                         camera=cams.get(key,()),preserve=True)
            for i,(key,left,right) in enumerate(changed) if left/fps<duration]
