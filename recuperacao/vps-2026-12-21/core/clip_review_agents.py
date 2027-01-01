"""Per-cut visual evidence and bounded correction handoff for the live engine."""
import cv2,numpy as np,math,json,hashlib
from dataclasses import asdict
VERSION='native-per-clip-review-v1'
def audit_frame(im):
 g=cv2.cvtColor(cv2.resize(im,(288,512),interpolation=cv2.INTER_AREA),cv2.COLOR_BGR2GRAY)
 # Exclude border and brand/footer, take clipped edge energy for robust central-band measure.
 blur=cv2.GaussianBlur(g,(0,0),1.2); hp=np.abs(g.astype(np.float32)-blur.astype(np.float32))
 area=hp[44:466,22:266];energy=np.maximum(0,area-2.0).mean(1)
 # Smooth row detail over a 12-pixel window; no hard decision by edge energy alone.
 energy=np.convolve(energy,np.ones(12)/12,mode='same')
 total=float(energy.sum())
 if total<8:return {'state':'DETAIL_UNCERTAIN','detail':round(total,2)}
 cdf=np.cumsum(energy)/total
 low=int(np.searchsorted(cdf,.12))+44;high=int(np.searchsorted(cdf,.88))+44
 ratio=(high-low)/512
 outer=float((energy[:100].sum()+energy[-100:].sum())/total)
 central=low>=110 and high<=390
 return {'state':'NARROW_SUSPECT' if ratio<=.39 and outer<.14 and central else 'NO_NARROW_SIGNAL','detail_span':round(ratio,3),'outer_detail':round(outer,3),'y':[low,high]}

def signature(plan):
    # The exact scene arrangement, not the nominal agent name, defines a correction.
    return hashlib.sha256(json.dumps([asdict(s) for s in plan],sort_keys=True,separators=(',',':'),allow_nan=False,default=lambda v:v.tolist()).encode()).hexdigest()
def _inspect(path,duration):
    cap=cv2.VideoCapture(str(path));samples=[]
    try:
        for factor in (.08,.25,.42,.58,.75,.92):
            at=float(duration)*factor;cap.set(cv2.CAP_PROP_POS_MSEC,at*1000);ok,im=cap.read()
            if not ok:samples.append({'at':round(at,2),'state':'DECODE_UNCERTAIN'});continue
            pos=cap.get(cv2.CAP_PROP_POS_MSEC)/1000
            if pos>0 and abs(pos-at)>1:samples.append({'at':round(at,2),'state':'SEEK_UNCERTAIN'});continue
            samples.append({'at':round(at,2),**audit_frame(im)})
    finally:cap.release()
    return samples
def inspect(path,duration):
    try:return _inspect(path,duration)
    except Exception:return [{'at':0.,'state':'DECODE_UNCERTAIN'}]
def suspect(samples):
    return sum(s['state']=='NARROW_SUSPECT' for s in samples)
def suggest(layout,adaptive,plan,samples,source_rows,w,h):
    if not source_rows or suspect(samples)<2:return None
    out=[]
    for sc in plan:
        local=[s for s in samples if sc.start<=s['at']<sc.end and s['state']=='NARROW_SUSPECT']
        if len(local)<2 or sc.mode!='content' or sc.camera or sc.content_panels or not sc.preserve:
            out.append(sc);continue
        pieces=adaptive.apply([sc],source_rows,w,h)
        if pieces!=[sc] and any(p.main_crop or p.content_panels for p in pieces):out.extend(pieces)
        else:out.append(sc)
    return out if signature(out)!=signature(plan) else None
def review_disposition(initial_bad,initial_stats,retry_bad,retry_stats,retry_failed,*,duplicate=False):
    # Output has already passed media + picture QA. A semantic disagreement
    # or insufficient matching samples is a warning, not a proven defect.
    def hard(bad,stats):
        return bool(bad or stats.get('issues'))
    if not retry_failed and not duplicate and not retry_stats.get('unproven_inset') and not hard(retry_bad,retry_stats):
        return 'candidate'
    if not hard(initial_bad,initial_stats):
        return 'original'
    if not duplicate and not hard(retry_bad,retry_stats):
        return 'candidate_warning'
    return 'block'

def receipt(plan,initial,final,stats,attempted,*,correction=False):
    # Never convert unknown sampling or an uncorrected narrow signal into approval.
    verified=(int(stats.get('samples',0))>=3 and not stats.get('unknown') and not stats.get('issues') and not stats.get('semantic_plan') and not stats.get('review_warning') and not stats.get('unproven_inset') and len(final)==6 and all(not s['state'].endswith('UNCERTAIN') for s in final) and suspect(final)==0)
    return {'version':VERSION,'state':'VISUAL_SAMPLES_VERIFIED' if verified else 'NEEDS_VISUAL_REVIEW','source_comparison_samples':int(stats.get('samples',0)),'unknown':int(stats.get('unknown',0)),'initial_narrow':suspect(initial),'final_narrow':suspect(final),'frames':final,'plan':signature(plan),'attempted':list(attempted),'correction_applied':bool(correction),'agents':['Diretor: proposed geometry','Editor: rendered exact plan','Revisor: measured final frames','Supervisor: bounded retry decision'],'review_warning':stats.get('review_warning'), 'publish_authorized':False}
def new_attempt(plan,attempted):
    sig=signature(plan)
    if sig in attempted:return False
    attempted.append(sig)
    return True

def file_digest(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        while block:=f.read(1024*1024):h.update(block)
    return h.hexdigest()
