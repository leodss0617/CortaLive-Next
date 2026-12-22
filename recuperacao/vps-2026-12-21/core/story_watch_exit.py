"""Bounded semantic and independent display proof for exiting a video reaction."""
import math,re
from .clip_series import norm

APPRAISAL=re.compile(r'\b(?:valeu|vale) (?:muit[oa] )?(?:a )?pena\b')

def label_frame(img):
    gray=img.mean(axis=2)
    sat=img.max(2)-img.min(2)
    dark=gray<55
    rich=(gray>45)&((sat>25)|(gray>115))
    if dark[0:13,55:238].mean()<.74:
        return 'motion'
    rail=dark[33:114,8:28].mean()
    right_dark=dark[34:107,212:230].mean()
    right_thumbs=rich[32:104,190:210].mean()
    if rail<.795 and right_dark>.72 and right_thumbs>.20:
        return 'watch'
    cols=[rich[52:127,a:b].mean() for a,b in ((44,79),(103,142),(166,202))]
    if rail>=.797 and rich[44:113,39:184].mean()>.20 and min(cols)>.14:
        return 'browse'
    return None

def watch_exit(spans,visual):
    if len(spans)>50 or len(visual)>28:return None
    rows=sorted((a,b,norm(t)) for a,b,t in spans if isinstance(t,str) and math.isfinite(a) and math.isfinite(b) and 0<=a<b)
    labels=sorted((t,k) for t,k in visual if math.isfinite(t) and t>=0 and k in ('motion','watch','browse'))
    for first,key in labels:
        if key!='browse':continue
        old=[t for t,k in labels if k=='watch' and first-19<=t<first]
        if len(old)<2 or first-old[-1]>7 or old[-1]-old[0]<3:continue
        if not any(k=='motion' and old[0]-18<=t<old[0] for t,k in labels):continue
        after=[t for t,k in labels if first<=t<=first+41 and k=='browse']
        if len(after)<7 or after[-1]-first<30 or any(y-x>9 for x,y in zip(after,after[1:])):continue
        if any(k in ('watch','motion') and first<t<after[-1] for t,k in labels):continue
        phrases=[]
        for i,(a,b,line) in enumerate(rows):
            if first-10<=a<=first+10 and b-a<=4 and APPRAISAL.search(line):
                phrases.append((a,b));continue
            if i+1<len(rows):
                c,d,next_line=rows[i+1]
                if first-12<=a<=first+8 and 0<=c-b<=.6 and 0<d-c<=3 and re.search(r'\b(?:valeu|vale)$',line) and re.match(r'^(?:muit[oa] )?(?:a )?pena\b',next_line):
                    phrases.append((b,d))
        if len(phrases)<2 or not 1.0<=phrases[-1][0]-phrases[0][1]<=11.:continue
        end=phrases[-1][1]
        if first-2<=end<=first+9:return end
    return None
