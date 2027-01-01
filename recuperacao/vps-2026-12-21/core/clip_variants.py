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
    for row in raw[:180]:
        if not isinstance(row,(list,tuple)) or len(row)<3:continue
        a,b,phrase=row[:3]
        if (type(a) in (int,float) and type(b) in (int,float) and math.isfinite(a) and math.isfinite(b)
            and 0<=a<b<=duration+.1 and isinstance(phrase,str) and phrase.strip()):
            clean.append((a,min(b,duration),phrase[:MAX_SPEECH_CHARS]))
    return clean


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
