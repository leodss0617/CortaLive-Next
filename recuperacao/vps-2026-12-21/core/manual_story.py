"""Manual marks: bounded look-ahead, conservative positive end evidence."""
from dataclasses import dataclass
import math
from pathlib import Path

from .context_v27 import story_slice, MAX_STORY_SECONDS
from .story_end_review import infer_spoken_end

PREROLL=75.
LOOKAHEAD=15.
REVIEW_EVERY=30.
MAX_PARTS=6
FIRST_REVIEW=170.
TAIL_REVIEW=60.
MARGIN=.04

@dataclass(frozen=True)
class Window:
    left: float
    anchor: float
    evidence_end: float
    connection: str
    closed: str | None
    part: int
    files: tuple
    offset: float

@dataclass(frozen=True)
class Decision:
    state: str
    right: float | None=None

def _groups(segments):
    groups=[]; pos=0.
    for s in segments:
        n=float(s['dur'])
        if not math.isfinite(n) or n<=0:raise ValueError('duração inválida')
        k=s.get('connection')
        if groups and groups[-1][2]==k:groups[-1]=(groups[-1][0],pos+n,k)
        else:groups.append((pos,pos+n,k))
        pos+=n
    return groups,pos

def plan(segments,anchor,*,checked=0.,final=False,part=1,left=None,connection=None):
    """Select only read-only closed source blocks, never bridge a reconnect."""
    if not math.isfinite(anchor) or not 0<=anchor or not 1<=part<=MAX_PARTS:return None
    groups,total=_groups(segments)
    # Boundary at a reconnect may not be reinterpreted as the preceding connection.
    group=next((g for g in groups if g[0]<=anchor<g[1] or anchor==total==g[1]),None)
    if group is None:return None
    lo,available,k=group
    if not k or k=='unavailable' or (part>1 and (connection!=k or left!=anchor)):return None
    left=max(lo,anchor-PREROLL) if part==1 else left
    cap=left+MAX_STORY_SECONDS
    evidence_end=min(cap+LOOKAHEAD,available)
    closed='interrupted' if available<total-MARGIN else ('source_ended' if final else None)
    earliest=left+(FIRST_REVIEW if part==1 else TAIL_REVIEW)
    if part==1:earliest=max(earliest,anchor+45.+LOOKAHEAD)
    if not closed and (evidence_end<earliest-MARGIN or
       (evidence_end<cap+LOOKAHEAD-MARGIN and evidence_end<checked+REVIEW_EVERY-MARGIN)):
        return None
    if evidence_end-left<(45. if part==1 else 5.):return None
    view=story_slice(segments,left,evidence_end)
    if not view:return None
    paths,offset,_=view
    if any(Path(x).is_symlink() for x in paths):return None
    return Window(left,anchor,evidence_end,k,closed,part,tuple(paths),offset)

def decide(window,spans):
    """Silence, loudness and missing ASR are never a verified conclusion."""
    total=window.evidence_end-window.left
    minimum=max(10. if window.part>1 else 14.,window.anchor-window.left+12.)
    spans=[s for s in spans if isinstance(s,(list,tuple)) and len(s)==3
           and type(s[1]) in (int,float) and s[1]+1.1>=minimum]
    end=infer_spoken_end(spans,total)
    cap=window.left+MAX_STORY_SECONDS
    if end is not None and minimum<=end<=MAX_STORY_SECONDS:
        return Decision('confirmed',round(window.left+end,3))
    if window.closed and window.evidence_end<=cap+MARGIN:
        return Decision(window.closed,min(cap,window.evidence_end))
    if window.evidence_end>=cap+LOOKAHEAD-MARGIN or (window.closed and window.evidence_end>cap):
        return Decision('continues' if window.part<MAX_PARTS else 'safety_bound',cap)
    return Decision('wait')



def decide_context(window,analysis):
    """Only accepted, matching multimodal proof may close speechless action."""
    from publisher_local.gemini_api import validate_analysis,usable_for_review
    total=window.evidence_end-window.left
    if not isinstance(analysis,dict) or analysis.get('cut_incomplete') is not False:
        return None
    checked=validate_analysis(analysis,total,analysis.get('continuity_candidate_ids',()))
    if not checked or not usable_for_review(checked,total,99,capture_accepted=True):return None
    anchor=window.anchor-window.left
    raw_end=checked['end_seconds']
    # The adjudicated action must contain the actual manually marked instant.
    if checked['start_seconds']>anchor+3. or raw_end<anchor+12.:return None
    proofs=[x['end_seconds'] for x in checked['evidence'] if x['confidence']>=.90
            and raw_end-5<=x['end_seconds']<=raw_end+3]
    if not proofs:return None
    end=max(raw_end,*proofs)+2.5
    if end<=MAX_STORY_SECONDS and total-end>=8:
        return Decision('confirmed',round(window.left+end,3))
    return None


def part_title(title,base,part,end):
    """A phase label is preserved by existing VPS delivery without changing metadata schema."""
    import re
    text=re.sub(r'\s*[—–-]\s*Parte\s+\d+(?:\s*\(Final\))?$','',(base or title).strip())
    label=f' — Parte {part}'+(' (Final)' if part>1 and end=='confirmed' else '')
    return (text[:150-len(label)].rstrip()+label) if part>1 or end=='continues' else title
