"""CortaLive 2.7: marks centered with 45s on each side; optionally expand to 75s per side."""
from __future__ import annotations
import re
from functools import lru_cache
import subprocess
import math
from pathlib import Path

BASE_HALF=45
MAX_HALF=75
STEP=15
MAX_STORY_SECONDS=300
MIN_STORY_SECONDS=90
STORY_PREROLL=75
STORY_LOOKAHEAD=25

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
    try:st=path.stat()
    except OSError:return False
    return _audio_boundary(str(path),round(local,3),round(dur,3),st.st_size,st.st_mtime_ns)

@lru_cache(maxsize=512)
def _audio_boundary(path,local,dur,size,mtime):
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

def story_slice(segments,left,right):
    """Slice closed segments without crossing an interruption."""
    cursor=0.;chosen=[];first=0.;groups=set()
    for seg in segments:
        end=cursor+float(seg['dur'])
        if end>left and cursor<right:
            path=Path(seg['path'])
            if not path.is_file():return None
            if not chosen:first=cursor
            chosen.append(path)
            if seg.get('connection'):groups.add(seg['connection'])
        cursor=end
    if not chosen or len(groups)>1 or 'unavailable' in groups or right>cursor+.01:return None
    return chosen,max(0.,left-first),round(right-left,3)


@lru_cache(maxsize=512)
def _segment_silences(path,duration,size,mtime):
    """Analyze closed blocks once; timestamps are relative to each block."""
    cmd=['ffmpeg','-hide_banner','-nostdin','-loglevel','info','-threads','1',
         '-i',path,'-vn','-af','silencedetect=noise=-34dB:d=1.2','-f','null','-']
    try:
        r=subprocess.run(cmd,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,text=True,timeout=20)
        if r.returncode or 'Audio:' not in r.stderr:return None
        start=None;intervals=[]
        for kind,value in re.findall(r'silence_(start|end):\s*(-?[\d.]+)',r.stderr):
            t=max(0.,min(duration,float(value)))
            if kind=='start':start=t
            elif start is not None:
                intervals.append((start,max(start,t)));start=None
        if start is not None:intervals.append((start,duration))
        return tuple(intervals)
    except (OSError,subprocess.TimeoutExpired,ValueError):return None

def quiet_fraction(segments,left,right):
    if right<=left:return None
    cursor=0.;covered=quiet=0.;groups=set()
    for seg in segments:
        duration=float(seg['dur']);end=cursor+duration
        if cursor<right and end>left:
            l=max(left,cursor);r=min(right,end)
            p=Path(seg['path'])
            try:st=p.stat()
            except OSError:return None
            intervals=_segment_silences(str(p),round(duration,3),st.st_size,st.st_mtime_ns)
            if intervals is None:return None
            groups.add(seg.get('connection') or '')
            covered+=r-l
            quiet+=sum(max(0.,min(r,cursor+b)-max(l,cursor+a)) for a,b in intervals)
        cursor=end
        if cursor>=right:break
    if len(groups)>1 or 'unavailable' in groups or covered<right-left-.03:return None
    return min(1.,quiet/max(.001,covered))

def story_continues(segments,timestamp):
    # A short pause, reaction without speech, missing audio or silence only
    # before the cut does not establish the end of a story.
    around=quiet_fraction(segments,timestamp-5,timestamp+5)
    later=quiet_fraction(segments,timestamp+5,timestamp+20)
    return not (around is not None and later is not None and around>=.70 and later>=.75)

def highlight_score(segments,left,right):
    """Duration-weighted score of recorded blocks; absent data is not evidence."""
    cursor=0.;covered=weighted=0.
    for seg in segments:
        end=cursor+float(seg['dur'])
        overlap=max(0.,min(right,end)-max(left,cursor))
        score=seg.get('score')
        if overlap and isinstance(score,(int,float)) and 0<score<=100:
            covered+=overlap;weighted+=overlap*score
        cursor=end
        if cursor>=right:break
    return weighted/covered if covered>=max(1.,(right-left)*.8) else None


class EditorialSkip(Exception):
    """Valid automatic source rejected by the configured editorial floor."""


def score_at_least(score, minimum):
    return type(score) in (int, float) and math.isfinite(score) and 0 < score <= 100 and score >= minimum


def rank_moment(segments, index, score, left, right, feedback=0.):
    """Rank compatible, complete windows. Never boost the admission score."""
    seg=segments[index]
    vicinity=[float(x['score']) for x in segments[max(0,index-1):index+2]
              if x is not seg and x.get('connection')==seg.get('connection')
              and score_at_least(x.get('score'), 0)]
    support=sum(vicinity)/len(vicinity) if vicinity else score
    isolated_penalty=max(0.,min(14.,(score-support-6.)*.45))
    try:
        quiet=quiet_fraction(segments,left,min(right,left+6.))
    except (OSError, ValueError, TypeError):
        quiet=None
    opener_penalty=8.*max(0.,(quiet-.45)/.55) if quiet is not None else 0.
    from .chat_signal import rank_bonus
    return score-isolated_penalty-opener_penalty+3.*max(-1.,min(1.,feedback))+rank_bonus(seg)


def check_review_moment(analysis,duration,score,minimum):
    """A validated, evidenced contextual review may veto an automatic cut."""
    if not isinstance(analysis,dict) or minimum<=0:return
    from publisher_local.gemini_api import validate_analysis,usable_for_review
    checked=validate_analysis(analysis,duration,analysis.get('continuity_candidate_ids',()))
    if (checked and usable_for_review(checked,duration,score,capture_accepted=True)
            and checked['engagement_score']<minimum):
        raise EditorialSkip(f'Potencial editorial {checked["engagement_score"]}/100 abaixo do mínimo {minimum}.')


def plan_story(segments,anchor,total,final=False,previous_end=0.,resume=False,continuation=None,editorial=False):
    """Conservative context window, with a hard 300s limit per part.

    The audio test is not a semantic guarantee. The subsequent Gemini quality
    gate can still reject a candidate that lacks a complete story.
    """
    automatic=continuation is None and (editorial or resume)
    if continuation is None:continuation=story_continues
    anchor=float(anchor);total=float(total)
    if not 0<=anchor<=total:return None
    # Limit the window to the contiguous capture group containing the anchor.
    pos=0.;groups=[]
    for seg in segments:
        end=pos+float(seg['dur']);key=seg.get('connection') or ''
        if groups and groups[-1][2]==key:groups[-1]=(groups[-1][0],end,key)
        else:groups.append((pos,end,key))
        pos=end
    group=next((g for g in groups if g[0]<=anchor<g[1] or anchor==total==g[1]),None)
    if not group or group[2]=='unavailable':return None
    lo,hi,_=group
    left=max(lo,previous_end,anchor if resume else anchor-(12 if editorial else STORY_PREROLL))
    if left>anchor:return None
    limit=left+MAX_STORY_SECONDS
    available=min(total,hi)
    closed=final or hi<total-.01
    right=max(left+(60 if resume else (25 if editorial else MIN_STORY_SECONDS)),anchor+(15 if editorial and not resume else 30.))
    right=min(right,limit)
    while True:
        if right>available:
            if not closed:return None
            right=available
            more=False
            break
        # Need actual recorded footage after a potential ending. At the
        # per-part limit, preserve the continuation rather than assume final.
        if right+STORY_LOOKAHEAD>available:
            if right>=limit-.001:
                more=not (closed and right>=available-.01)
                break
            if not closed:return None
            right=min(limit,available)
            more=right<available-.01
            break
        more=bool(continuation(segments,right))
        if automatic:
            # Propose a variable context window, not a semantic ending.
            # Compare sustained activity on both sides, not a single pause.
            baseline=highlight_score(segments,max(lo,anchor-10),min(available,anchor+10))
            following=highlight_score(segments,right,min(available,right+25))
            threshold=max(65.,(baseline or 85.)-20.)
            elapsed=right-left
            if not more:
                # Resume after a pause if there is meaningful activity ahead.
                more=following is not None and following>=threshold
            elif elapsed>=75 and following is not None and following<threshold:
                # Retain a generous tail before proposing the candidate.
                right=min(limit,available,right+25.)
                more=False
            elif elapsed>=120 and following is None:
                # Missing scores are not evidence of an endless story.
                right=min(limit,available,right+25.)
                more=False
        if not more or right>=limit-.001:break
        right=min(limit,right+STEP)
    if right-left<(5 if resume and closed else (15 if editorial else 45) if closed else 60 if resume else (25 if editorial else MIN_STORY_SECONDS)):return None
    plan=story_slice(segments,left,right)
    if plan is None:return None
    return (*plan,left,right,bool(more and right>=limit-.001 and not (closed and right>=available-.01)))
