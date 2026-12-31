"""Measured screen text plus a separate animated source region, not a webcam.
Only use when stable dense text and localized right-side motion are both proven.
All crops are source pixels; uncertain or broad activity retains the full scene.
"""
import numpy as np

def _text_mask(a):
    import cv2
    binary=(a>125).astype('uint8')
    _,labels,stats,_=cv2.connectedComponentsWithStats(binary)
    mask=np.zeros_like(binary)
    for i,(x,y,w,h,area) in enumerate(stats[1:],1):
        if 1<=w<=24 and 1<=h<=5 and 2<=area<=65:
            mask[labels==i]=1
    return mask

def _right_panels(rows,start,end):
    import cv2
    frames=[(t,cv2.resize(g,(320,180),interpolation=cv2.INTER_AREA) if g.shape!=(180,320) else g)
            for t,_,g in rows if start<=t<end and getattr(g,'ndim',0)==2]
    if len(frames)<4:return ()
    times=[t for t,_ in frames]
    if times[0]-start>5.6 or end-times[-1]>5.6 or max(np.diff(times))>6.0:return ()
    f=np.stack([g for _,g in frames]).astype('int16')
    median=np.median(f,axis=0)
    if np.mean(median<60)<.70:return ()
    stable=np.mean(np.stack([_text_mask(g) for _,g in frames]),axis=0)>=.75
    counts=stable.sum(0).reshape(16,20).sum(1);threshold=max(55,.53*float(counts.max()))
    groups=[];lo=None
    for i,b in enumerate([*counts,0]):
        if b>=threshold and lo is None:lo=i
        if b<threshold and lo is not None:groups.append((lo,i));lo=None
    good=[(a,b) for a,b in groups if 4<=b-a<=7 and 2<=a and b<=11]
    if len(good)!=1:return ()
    a,b=good[0]; left=a*20;right=b*20
    tx=stable[:,left:right];ys,xs=np.where(tx)
    if len(xs)<350 or len(set(ys//15))<7:return ()
    # Keep the entire column and adjacent margins, not individual lines.
    text=(max(0,left-7)/320, max(0,int(ys.min())-7)/180,0.,0.)
    l,t=text[:2];r=min(320,right+7)/320;bottom=min(180,int(ys.max())+10)/180
    if bottom-t<.65:return ()
    text=(l,0.,r-l,1.)
    diff=np.abs(np.diff(f,axis=0))
    movement=np.mean(diff>22,axis=0)>=.32
    area=float(movement.mean())
    if not .012<=area<=.13:return ()
    # Right-side animation must be independent of the stable text and of
    # any upper-left camera. A wide-pan or active second panel is ambiguous.
    yy,xx=np.where(movement)
    if len(xx)<300 or np.mean(xx>right+7)<.95:return ()
    x0=float(np.quantile(xx,.01));x1=float(np.quantile(xx,.99))
    y0=float(np.quantile(yy,.01));y1=float(np.quantile(yy,.99))
    if x0/320<r+.025 or y0/180<.15 or (y1-y0)<45 or (x1-x0)<24:return ()
    # Expand to include the full moving body and its nearby speech bubble.
    # Keep all observed meaningful right-side motion (including intermittent
    # captions), but don't infer a camera or mask another participant.
    intermittent=np.any(diff>24,axis=0);intermittent[:,:right+8]=False
    iy,ix=np.where(intermittent)
    if len(ix)>0:
        x0=min(x0,float(np.quantile(ix,.01)));x1=max(x1,float(np.quantile(ix,.99)))
        y0=min(y0,float(np.quantile(iy,.025)));y1=max(y1,float(np.quantile(iy,.99)))
    al=max(r+.006,(x0-15)/320);ar=min(1.,(x1+16)/320)
    at=max(0.,(y0-11)/180);ab=min(1.,(y1+12)/180)
    if ar-al<.18 or ar-al>.42 or ab-at<.35 or al<=r:return ()
    # Text is the main scene. The top is only the independently measured
    # moving region, with no semantic claim of a separate live camera.
    return ((al,at,ar-al,ab-at),text)

def _legacy_panels(rows,start,end):
    # Keep existing right-side behavior. The same measured geometry applies
    # to source layouts with an avatar at the left; never mirror the output.
    right=_right_panels(rows,start,end)
    if right:return right
    mirrored=[(t,faces,g[:,::-1]) for t,faces,g in rows if getattr(g,'ndim',0)==2]
    result=_right_panels(mirrored,start,end)
    if not result:return ()
    def restore(rect):
        x,y,w,h=rect
        return (max(0.,1-x-w),y,w,h)
    actor,text=map(restore,result)
    x,y,w,h=text
    left=max(0.,x-.025);right=min(1.,x+w+.025)
    return actor,(left,y,right-left,h)


def _scrolling_left(rows,start,end):
    # A scrolling discussion changes individual glyphs; require a stable
    # screen-space column across distinct frames plus separate lower-side motion.
    import cv2
    frames=[(t,cv2.resize(g,(320,180),interpolation=cv2.INTER_AREA) if g.shape!=(180,320) else g)
            for t,_,g in rows if start<=t<end and getattr(g,'ndim',0)==2]
    if len(frames)<4:return ()
    times=[t for t,_ in frames]
    if times[0]-start>5.6 or end-times[-1]>5.6 or max(np.diff(times))>6.0 or any(b<=a for a,b in zip(times,times[1:])):return ()
    f=np.stack([g for _,g in frames]);n=len(f)
    if (np.median(f,axis=0)<60).mean()<.74:return ()
    masks=np.stack([_text_mask(g) for g in f])
    counts=np.median(masks.sum(1).reshape(n,16,20).sum(2),axis=0)
    threshold=max(40,.45*float(counts.max()))
    groups=[];left=None
    for i,b in enumerate([*counts,0]):
        if b>=threshold and left is None:left=i
        if b<threshold and left is not None:groups.append((left,i));left=None
    good=[(a,b) for a,b in groups if 3<=b-a<=7 and 3<=a and b<=12]
    if len(good)!=1:return ()
    a,b=good[0];weak=max(15,.12*float(counts.max()))
    if a>3 and counts[a-1]>=weak:a-=1
    if b<12 and counts[b]>=weak:b+=1
    left,right=a*20,b*20
    if not 75<=left<=145 or not 125<=right<=240 or right-left<65:return ()
    vertical=np.median(masks[:,:,left:right].sum(2).reshape(n,12,15).sum(2),axis=0)
    if (vertical>=12).sum()<7:return ()
    diff=np.abs(np.diff(f.astype('int16'),axis=0))
    motion=(diff>22).mean(0)>=.32;top=48
    actor=motion.copy();actor[:top]=False;actor[:,left+3:]=False
    yy,xx=np.where(actor)
    if len(xx)<400 or not .012<=actor.mean()<=.14:return ()
    if motion[top:,right+8:].sum()>.20*len(xx):return ()
    x0,x1=np.quantile(xx,[.01,.99]);y0,y1=np.quantile(yy,[.01,.99])
    if x1-x0<24 or y1-y0<45 or x1>left+2:return ()
    # Preserve the moving body and surrounding speech bubble; do not include
    # upper-left webcam, which may be empty, as an invented actor panel.
    ar=min(1.,(x1+13)/320);al=max(0.,(x0-15)/320)
    at=max(.25,(y0-14)/180);ab=min(1.,(y1+12)/180)
    if not .18<=ar-al<=.36 or ab-at<.35:return ()
    l=max(0.,(left-4)/320);r=min(1.,(right+4)/320)
    return ((al,at,ar-al,ab-at),(l,0.,r-l,1.))

def panels(rows,start,end):
    prior=_legacy_panels(rows,start,end)
    if prior:return prior
    left=_scrolling_left(rows,start,end)
    mirrored=_scrolling_left([(t,fs,g[:,::-1]) for t,fs,g in rows if getattr(g,'ndim',0)==2],start,end)
    if bool(left)==bool(mirrored):return ()
    if left:return left
    return tuple((max(0.,1-x-w),y,w,h) for x,y,w,h in mirrored)
