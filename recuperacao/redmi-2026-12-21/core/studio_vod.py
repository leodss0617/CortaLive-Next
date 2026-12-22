"""Bounded, local-only highlights for a user-imported video."""
from array import array
from pathlib import Path
import json, math, shutil, subprocess, sys, tempfile, wave
from statistics import median
from .studio_export import render

BLOCK=8000
MAX_SECONDS=1800
WINDOW=20

def _db(amplitude):
    return 20*math.log10(max(1.,amplitude)/32768)

def _score(chunk,previous):
    if not chunk:return 0.,-90.
    mean=_db(math.sqrt(sum(x*x for x in chunk)/len(chunk)))
    peak=_db(max(map(abs,chunk)))
    frame=max(1,BLOCK//10)
    quiet=0
    for i in range(0,len(chunk),frame):
        part=chunk[i:i+frame]
        rms=math.sqrt(sum(x*x for x in part)/len(part))
        if _db(rms)<-38:quiet+=len(part)
    baseline=median(previous[-12:]) if previous else -29.
    surprise=max(0,min(25,(mean-baseline)*3.5))
    intensity=max(0,min(25,(mean+45)*1.4))
    transient=max(0,min(20,(peak-mean-4)*1.2))
    activity=20*(1-quiet/len(chunk))
    if mean<=-65:return 0.,mean
    return min(100,10+intensity+transient+surprise+activity),mean

def _select(audio,duration,scratch):
    from . import context_v27 as context
    rows=[];history=[];pos=0.
    for i in range(0,len(audio),BLOCK*WINDOW):
        chunk=audio[i:i+BLOCK*WINDOW]
        length=min(len(chunk)/BLOCK,max(0.,duration-pos))
        if length<=0:break
        wavepath=Path(scratch)/f'bloco-{i}.wav'
        with wave.open(str(wavepath),'wb') as out:
            out.setparams((1,2,BLOCK,0,'NONE','not compressed'))
            if sys.byteorder!='little':chunk.byteswap()
            out.writeframes(chunk.tobytes())
            if sys.byteorder!='little':chunk.byteswap()
        score,mean=_score(chunk,history);history.append(mean)
        rows.append({'path':str(wavepath),'dur':length,'score':score,
                     'connection':'video-importado','anchor':pos+length/2})
        pos+=length
    if not rows or pos<9.8:raise ValueError('O áudio não cobre tempo suficiente do vídeo.')
    if all(r['score']==0 for r in rows):
        return [(0.,min(duration,45.))]
    # Use the live context planner, but no live minimum: the owner
    # explicitly chose to process this video. Rank by surrounding activity.
    ranked=[]
    for r in rows:
        a=r['anchor']
        if r['score']<=0:continue
        around=context.highlight_score(rows,max(0.,a-20),min(pos,a+25))
        ranked.append((.55*r['score']+.45*(around or r['score']),a))
    found=[]
    for _,anchor in sorted(ranked,key=lambda x:(-x[0],x[1])):
        if any(a-4<anchor<b+4 for a,b in found):continue
        before=max((b for a,b in found if b<=anchor),default=0.)
        plan=context.plan_story(rows,anchor,pos,final=True,previous_end=before,editorial=True)
        if plan is None:continue
        a,b=plan[3:5];b=min(b,duration)
        if b-a<9.8 or any(a<y+4 and b>x-4 for x,y in found):continue
        found.append((a,b))
        if len(found)>=3:break
    if found:return sorted(found)
    return [(0.,min(duration,max(30.,min(45.,pos))))]

def moments(path,duration):
    if not 10<=duration<=MAX_SECONDS:raise ValueError('Escolha um vídeo de 10 segundos a 30 minutos.')
    cmd=['nice','-n','12','ffmpeg','-nostdin','-v','error','-threads','1','-i',str(path),'-map','0:a:0',
         '-vn','-t',str(MAX_SECONDS),'-ar',str(BLOCK),'-ac','1','-c:a','pcm_s16le','-f','s16le','pipe:1']
    try:b=subprocess.check_output(cmd,stderr=subprocess.DEVNULL,timeout=105)
    except (OSError,subprocess.SubprocessError) as e:raise ValueError('Não foi possível analisar o áudio desse vídeo.') from e
    if not b or len(b)>MAX_SECONDS*BLOCK*2:raise ValueError('Não foi possível ler o áudio desse vídeo.')
    a=array('h',b[:len(b)//2*2])
    if sys.byteorder!='little':a.byteswap()
    with tempfile.TemporaryDirectory(prefix='cortalive-audio-') as scratch:
        return _select(a,duration,scratch)

def directory(studio,pid):
    return studio.folder(pid)/'cortes-de-video'

def existing(studio,pid):
    file=directory(studio,pid)/'cortes.json'
    if not file.is_file():return None
    return json.loads(file.read_text())

def generate(studio,project,media_id,notify=lambda *_:None):
    source,meta=studio.media(project,media_id)
    if meta['kind']!='video' or not meta['audio']:
        raise ValueError('Escolha um vídeo com áudio para analisar.')
    folder=directory(studio,project['id'])
    previous=existing(studio,project['id'])
    if previous is not None:
        if previous['media']!=media_id:raise ValueError('Crie outro projeto para analisar um vídeo diferente.')
        return previous
    if folder.exists():raise ValueError('Já há uma saída gerada neste projeto.')
    slices=moments(source,meta['duration'])
    stages=Path(tempfile.mkdtemp(prefix='.cortes-vod-',dir=folder.parent))
    clips=[]
    try:
        for i,(start,end) in enumerate(slices,1):
            clip=dict(project,timeline=[{'media':media_id,'start':start,'end':end}],layers=[],music=None,voice=1)
            clip.update(format='9:16',resolution=720)
            name=f'corte-{i}.mp4'
            notify('rendering',i)
            render(studio,clip,stages/name)
            clips.append({'index':i,'start':start,'end':end,'name':name})
        result={'media':media_id,'clips':clips}
        (stages/'cortes.json').write_text(json.dumps(result))
        stages.rename(folder)
        return result
    finally:
        if stages.is_dir():shutil.rmtree(stages)
