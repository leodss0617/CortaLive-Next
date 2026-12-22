"""Conservative editorial prompts based on the project's visual changes."""
import subprocess

def changes(path, start, length):
    length=min(24,length)
    if length<1:return []
    w,h=48,28
    try:
        out=subprocess.run(['nice','-n','15','ffmpeg','-hide_banner','-loglevel','error','-nostdin',
            '-threads','1','-ss',str(start),'-i',str(path),'-t',str(length),'-an',
            '-filter_threads','1','-vf',f'fps=4,scale={w}:{h},format=gray',
            '-c:v','rawvideo','-threads','1','-f','rawvideo','pipe:1'],capture_output=True,timeout=8,check=True).stdout
    except (subprocess.SubprocessError,OSError):
        return []
    size=w*h
    frames=[out[i:i+size] for i in range(0,len(out)-size+1,size)]
    return [i/4 for i,(a,b) in enumerate(zip(frames,frames[1:]),1)
            if sum(abs(x-y) for x,y in zip(a,b))/size>=58]

def suggest(p,store=None):
    media={m['id']:m for m in p['media']}
    if not p['timeline']:return []
    used={r['media'] for r in p['timeline']+p['layers']}
    inserts=[m for m in p['media'] if m['kind'] in ('image','video') and m['id'] not in used]
    from .studio_speed import scene_length, scene_speed
    total=sum(scene_length(r) for r in p['timeline'])
    if not inserts or total<2:return []
    choices=[]
    elapsed=scanned=0
    for row in p['timeline']:
        length=scene_length(row)
        rate=scene_speed(row)
        if length>=2:
            src=media[row['media']]
            events=[]
            if store and src['kind']=='video' and scanned<2:
                path,_=store.media(p,src['id'])
                events=[t/rate for t in changes(path,row['start'],row['end']-row['start'])]
                scanned+=1
            moment=next((t for t in events if t>=.75 and t+1<=length),None)
            at=round(elapsed+(moment if moment is not None else min(2,length/3)),2)
            if any(abs(l['at']-at)<2 for l in p['layers']):
                elapsed+=length
                continue
            m=inserts[len(choices)%len(inserts)]
            span=min(2,total-at,m['duration'] if m['kind']=='video' else 2)
            if span>=.2:
                label='Mudança visual detectada; experimente um apoio aqui' if moment is not None else 'Experimente um apoio visual neste trecho'
                choices.append(dict(at=at,media=m['id'],start=0,end=round(span,3),label=label))
        elapsed+=length
        if len(choices)>=3:break
    return choices

