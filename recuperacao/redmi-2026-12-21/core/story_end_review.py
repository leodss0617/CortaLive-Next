"""Conservative evidence for the end of a long automatic clip."""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import re
import shutil
import time

from .clip_series import norm, words

_END = re.compile(
    r'\b(?:fim da historia|o assunto (?:terminou|encerrou)|'
    r'(?:foi|esta|ficou) (?:resolvid[oa]|encerrad[oa]|concluid[oa])|'
    r'(?:rodada|partida|disputa|missao|historia|aposta|desafio|corrida|luta|'
    r'competicao|conversa|briga|discussao|problema)(?:[\w ]{0,28}) (?:terminou|acabou|encerrou))\b')
_CHANGE = re.compile(
    r'^(?:(?:bom|beleza|enfim|certo|gente)[ ,.!]+)?(?:'
    r'mudando (?:de )?assunto|em outro assunto|agora (?:vamos|eu vou) (?:falar de|para outro|mudar de assunto)|'
    r'passando (?:para|pra) (?:outro assunto|outra coisa|a proxima)|'
    r'(?:falando|voltando) de outra coisa|outro assunto)\b')
_UNRESOLVED = re.compile(r'\b(?:nao|nem|ainda|quase|talvez|supostamente|'
                         r'sera|se|depois|mas|porem|so que|espera|parece)\b')
_CARRY = re.compile(r'\b(?:mesmo|mesma|voltou|novamente|de novo|continua|continuou|'
                    r'continuidade|isso ai|essa historia|esse assunto)\b')
_NEUTRAL = {'resolvido','resolvida','concluido','concluida','encerrado','encerrada',
            'mudando','passando','voltando'}


def infer_spoken_end(spans, duration):
    """Require spoken resolution plus an independently spoken topic change."""
    clean = []
    for span in spans:
        if not isinstance(span,(tuple,list)) or len(span)!=3:continue
        a,b,raw=span
        if type(a) not in (int,float) or type(b) not in (int,float) or not 0<=a<b<=duration or not isinstance(raw,str):continue
        text=norm(raw).strip()
        if text and not text.startswith(('[','(','♪')):clean.append((a,b,text))
    clean.sort()
    for (a,b,first),(c,z,second) in zip(clean,clean[1:]):
        if not 27<=b<=duration-15 or not 1.4<=c-b<=10 or '?' in first:continue
        if not _END.search(first) or _UNRESOLVED.search(first) or not _CHANGE.match(second):continue
        tail=second[_CHANGE.match(second).end():]
        if _CARRY.search(tail):continue
        topics=words(first)-_NEUTRAL
        next_topics=words(tail)-_NEUTRAL
        if len(topics)<2 or len(next_topics)<2 or topics & next_topics:continue
        # Do not leave the next sentence in the output.
        return round(b+1.1,3)
    return None


def _audio_windows(folder,files,offset,duration):
    records=json.loads((folder/'capture-timeline.json').read_text(encoding='utf8'))
    paths=list(map(Path,files))
    start=next(i for i,r in enumerate(records) if Path(r['path'])==paths[0])
    relevant=records[start:start+len(paths)]
    if [Path(r['path']) for r in relevant]!=paths or len({r.get('connection') for r in relevant})!=1:return []
    total=sum(float(r['dur']) for r in relevant)
    if not math.isfinite(total) or total<offset+duration-.1:return []
    ranges=[];pos=0.
    for row,p in zip(relevant,paths):
        dur=float(row['dur']);nxt=pos+dur
        if not math.isfinite(dur) or dur<=0 or p.is_symlink() or p.parent!=paths[0].parent:return []
        ranges.append((pos-offset,nxt-offset,p,float(row.get('score') or 0.)))
        pos=nxt
    eligible=[]
    for i,(a,b,p,s) in enumerate(ranges[:-1]):
        if 31<=b<=duration-22 and b-a>=12:
            next_score=ranges[i+1][3]
            if s>=62 and next_score>=36 and s-next_score>=11:
                eligible.append((s-next_score,b))
    centers=[]
    for at in (46.,87.,133.):
        if at+10<duration-6:centers.append(at)
    for _,at in sorted(eligible,reverse=True):
        if all(abs(at-old)>=13 for old in centers):centers.append(at)
        if len(centers)>=6:break
    return ranges,sorted(centers[:6])


def _spoken_evidence(folder,files,offset,duration,base,stop,budget=42.):
    from .moment_preview import RATE,run,_asr
    home=Path(os.environ.get('CORTALIVE_PUBLISHER_HOME',Path.home()/'.cortalive-publisher-local'))
    binary=os.environ.get('CORTALIVE_WHISPER_CLI') or (str(home/'bin/whisper-cli') if os.access(home/'bin/whisper-cli',os.X_OK) else shutil.which('whisper-cli'))
    catalog=Path(base)/'models/huggingface/hub/models--Systran--faster-whisper-base/snapshots'
    model=Path(os.environ.get('CORTALIVE_WHISPER_CPP_MODEL',home/'models'/'ggml-base.bin'))
    if not (binary and model.is_file()) and not any((p/'model.bin').is_file() for p in catalog.glob('*')):return []
    data=_audio_windows(folder,files,offset,duration)
    if not data:return []
    ranges,centers=data
    deadline=time.monotonic()+budget
    def remaining():return 0. if stop() else deadline-time.monotonic()
    bins={}
    for center in centers:
        if remaining()<11:break
        a,b=center-8.,center+9.
        chunks=[];covered=0.
        for start,end,p,_ in ranges:
            x,y=max(a,start),min(b,end)
            if y<=x:continue
            raw=run(['ffmpeg','-v','error','-nostdin','-threads','1','-ss',f'{x-start:.5f}',
                     '-i',str(p),'-t',f'{y-x:.5f}','-vn','-ac','1','-ar',str(RATE),'-f','s16le','pipe:1'],remaining)
            if raw is None or abs(len(raw)/(2*RATE)-(y-x))>.20:
                chunks=[];break
            length=round((y-x)*RATE)*2
            chunks.append(raw[:length].ljust(length,b'\0'));covered+=y-x
        if chunks and abs(covered-(b-a))<.04:bins[a]=b''.join(chunks)
    out=[]
    for key,spans in _asr(bins,base,remaining,timed=True).items():
        out.extend((key+a,key+b,txt) for a,b,txt in spans)
    return out


def review_task(engine,task,progress,stop):
    """Same preflight for local and remote automatic render; fail closed."""
    _,jid,cid,files,offset,duration,score=task
    if duration<145 or stop() or not files:return None
    from .context_v27 import check_review_moment
    from .dynamic_layout import read_source_context,contextual_end
    home=Path(os.environ.get('CORTALIVE_PUBLISHER_HOME',Path.home()/'.cortalive-publisher-local'))
    state,analysis=read_source_context(home,cid,files,offset,duration,full=True)
    if state=='READY':
        from .render_queue_v28 import _minimum
        check_review_moment(analysis,duration,score,_minimum(engine,jid))
        proposed=contextual_end(analysis,duration,score)
        if 27<=proposed<=duration-12:return proposed,'contexto confirmado'
        if analysis.get('cut_incomplete') is True:return None
    from .heavy_work import heavy_work_slot,WorkUnavailable
    try:
        with heavy_work_slot(engine.DATA/'heavy-work.lock',blocking=False,min_available_kb=700*1024):
            progress(3,'Procurando desfecho antes da edição')
            spans=_spoken_evidence(engine.DATA/'sessions'/jid,files,offset,duration,engine.DATA,stop)
        if stop():return None
        end=infer_spoken_end(spans,duration)
        return (end,'fala concluída e assunto seguinte diferente') if end is not None else None
    except (OSError,ValueError,TypeError,KeyError,StopIteration,IndexError,WorkUnavailable):
        return None
