"""CortaLive 2.7: marks centered with 45s on each side; optionally expand to 75s per side."""
from __future__ import annotations
import re
import subprocess
from pathlib import Path

BASE_HALF=45
MAX_HALF=75
STEP=15

def window(anchor,total,half=BASE_HALF):
    anchor=max(0.,float(anchor));total=max(0.,float(total))
    half=max(BASE_HALF,min(MAX_HALF,int(half)))
    start=max(0.,anchor-half)
    end=min(total,anchor+half+max(0.,half-anchor))
    return start,end

def segment_at(segments,timestamp):
    pos=0.
    for s in segments:
        nxt=pos+float(s['dur'])
        if pos<=timestamp<=nxt:
            path=Path(s['path'])
            return (path,timestamp-pos,float(s['dur'])) if path.is_file() else None
        pos=nxt
    return None

def appears_unfinished(segments,timestamp):
    """Audio continuity heuristic, NOT a semantic guarantee that a topic is unfinished."""
    point=segment_at(segments,timestamp-0.1)
    if point is None:return False
    path,local,dur=point
    start=max(0.,local-6.)
    length=min(6.,max(0.,dur-start))
    if length<2.:return False
    cmd=['ffmpeg','-hide_banner','-nostdin','-loglevel','info','-ss',str(round(start,2)),
         '-i',str(path),'-t',str(round(length,2)),'-vn',
         '-af','silencedetect=noise=-34dB:d=0.8','-f','null','-']
    try:
        proc=subprocess.run(cmd,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,text=True,timeout=18)
        if proc.returncode or 'Audio:' not in proc.stderr:return False
        starts=[float(x) for x in re.findall(r'silence_start:\s*([\d.]+)',proc.stderr)]
        ends=[float(x) for x in re.findall(r'silence_end:\s*([\d.]+)',proc.stderr)]
        # If the last silence never ended, do not extend a silent ending.
        if starts and (not ends or ends[-1]<starts[-1]):return False
        for end,duration in re.findall(r'silence_end:\s*([\d.]+)\s*\|\s*silence_duration:\s*([\d.]+)',proc.stderr):
            if float(end)>=length-3.5 and float(duration)>=1.15:return False
        return True
    except (OSError,subprocess.TimeoutExpired):return False

def planned_half(anchor,total,segments,final=False,continuation=appears_unfinished):
    anchor=float(anchor)
    if not final and total<anchor+BASE_HALF+max(0.,BASE_HALF-anchor):return None
    half=BASE_HALF
    for boundary in (BASE_HALF,BASE_HALF+STEP):
        if total<anchor+boundary:break
        if not continuation(segments,anchor+boundary):break
        half+=STEP
        if not final and total<anchor+half+max(0.,half-anchor):return None
    return half

def crosses_connection(segments,anchor,total,half):
    left,right=window(anchor,total,half)
    cursor=0.
    groups=set()
    for seg in segments:
        end=cursor+float(seg['dur'])
        if end>left and cursor<right and seg.get('connection'):
            groups.add(seg['connection'])
        cursor=end
    return len(groups)>1 or 'unavailable' in groups


def clip_slice(segments,anchor,total,half):
    if crosses_connection(segments,anchor,total,half):return None
    left,right=window(anchor,total,half)
    cursor=0.;chosen=[];first=0.
    for seg in segments:
        end=cursor+float(seg['dur'])
        if end>left and cursor<right:
            path=Path(seg['path'])
            if not path.is_file():return None
            if not chosen:first=cursor
            chosen.append(path)
        cursor=end
    if not chosen or right-left<5:return None
    return chosen,max(0.,left-first),min(150.,round(right-left,3))
