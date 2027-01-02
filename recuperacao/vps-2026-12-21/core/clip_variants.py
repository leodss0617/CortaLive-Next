"""On-demand alternate edits belong to the original, never to publication."""
import math

MODES=('auto_abertura','auto_reacao','auto_conteudo')
# Match the narrative cursor's bounded speech payload; retain whole phrases.
MAX_SPEECH_CHARS=250
SQL_MODES="('auto_abertura','auto_reacao','auto_conteudo')"
REQUESTED={m.replace('auto_', 'variacao_', 1):m for m in MODES}
FRAMING={'auto_reacao':'layout_reaction_large','auto_conteudo':'layout_content'}


def speech_lines(raw,duration):
    clean=[]
    if not isinstance(raw,(list,tuple)):return clean
    for row in raw[:600]:
        if not isinstance(row,(list,tuple)) or len(row)<3:continue
        a,b,phrase=row[:3]
        if (type(a) in (int,float) and type(b) in (int,float) and math.isfinite(a) and math.isfinite(b)
            and 0<=a<b<=duration+.1 and isinstance(phrase,str) and phrase.strip()):
            clean.append((a,min(b,duration),phrase[:MAX_SPEECH_CHARS]))
    return clean


def merge_story_speech(parts, duration):
    """Map private part speech to the concatenated actual MP4 timebase."""
    if not isinstance(parts,(list,tuple)) or not parts or not isinstance(duration,(int,float)) or not math.isfinite(duration):
        return []
    if len(parts)>12:return []
    elapsed=0.; combined=[]
    for part in parts:
        if not isinstance(part,dict):return []
        length=part.get('duration')
        if type(length) not in (int,float) or not math.isfinite(length) or length<=0 or 'variant_speech' not in part:return []
        for a,b,text in speech_lines(part['variant_speech'],length):
            if elapsed+a<duration:
                combined.append((round(elapsed+a,3),round(min(duration,elapsed+b),3),text))
        elapsed+=length
    if abs(elapsed-duration)>max(.4,.08*len(parts)):return []
    return speech_lines(combined,duration)

def representative_speech(raw,duration,limit=180):
    """Keep first and last evidence as well as the intervening chronology."""
    rows=speech_lines(raw,duration)
    if len(rows)<=limit:return rows
    return [rows[round(i*(len(rows)-1)/(limit-1))] for i in range(limit)]

def style_graph(graph,variant):
    """Keep the real imagery and brand; different treatments never splice events."""
    styles={
        'auto_abertura':"drawbox=x=30:y=24:w=96:h=6:color=0x00C4DE@0.85:t=fill:enable='between(t,0,2.5)',eq=contrast=1.025",
        'auto_reacao':'eq=saturation=1.075:contrast=1.01',
        'auto_conteudo':'unsharp=5:5:0.30:5:5:0.0',
    }
    if variant not in styles:return graph
    if not graph.endswith('[out]'):raise ValueError('Saída de enquadramento indisponível')
    return graph[:-5]+'[variant_base];[variant_base]'+styles[variant]+'[out]'
