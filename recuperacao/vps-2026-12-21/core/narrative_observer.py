"""Shadow evidence: never changes cuts, scores, queue, or publishing authority."""
from __future__ import annotations
from pathlib import Path
import math, subprocess, tempfile
from urllib.parse import urlsplit
from .story_end_review import infer_spoken_end

def supports_visual(url):
    try:
        u=urlsplit(url)
        return u.scheme=='https' and u.hostname in ('kick.com','www.kick.com') and u.path.rstrip('/').lower()=='/elgatowin'
    except (ValueError,TypeError):
        return False

def observe_speech(lines, duration):
    rows=[tuple(x[:3]) for x in lines if isinstance(x,(list,tuple)) and len(x)>=3]
    proposed=infer_spoken_end(rows,duration)
    return {'schema':1,'mode':'shadow','speech_state':'CANDIDATE' if proposed is not None else 'UNCONFIRMED' if rows else 'NO_SPEECH',
            'proposed_end':proposed,'story_complete':False,'publish_authorized':False,'visual_state':'NOT_APPLICABLE','visual_events':[]}

def observe(url, source, start, duration, lines):
    result=observe_speech(lines,duration)
    if not supports_visual(url): return result
    result['visual_state']='UNAVAILABLE'
    if not Path(source).is_file() or not math.isfinite(start) or not math.isfinite(duration) or not (0<=start and 0<duration<=480):return result
    try:
        import cv2
        from .narrative_visual import default_detector,Witness
        with tempfile.TemporaryDirectory(prefix='narrative-observer-') as d:
            r=subprocess.run(['nice','-n','19','ffmpeg','-v','error','-nostdin','-threads','1','-ss',f'{start:.6f}','-i',str(source),'-t',f'{duration:.6f}','-an','-vf','fps=1,scale=640:360','-filter_threads','1','-threads','1','-q:v','3','-start_number','0',str(Path(d)/'%06d.jpg')],capture_output=True,timeout=300)
            if r.returncode:return result
            frames=sorted(Path(d).glob('*.jpg'))
            if len(frames)<max(1,int(duration)-1):return result
            detector=default_detector(); witness=Witness();events=[]
            for p in frames:
                t=int(p.stem)
                event=witness.feed(t,detector.frame(cv2.imread(str(p))))
                if event:events.append(event)
            result.update(visual_state='OBSERVED',visual_events=events,visual_tail=witness.state,visual_open_start=witness.start,visual_frames=len(frames))
    except (OSError,ValueError,RuntimeError,ImportError,subprocess.TimeoutExpired):
        return result
    return result
