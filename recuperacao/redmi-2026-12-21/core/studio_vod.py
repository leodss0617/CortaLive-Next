"""Bounded, local-only highlights for a user-imported video."""
from array import array
from pathlib import Path
import json, math, shutil, subprocess, sys, tempfile
from statistics import median
from .studio_export import render

BLOCK=4000
MAX_SECONDS=1800
def picks(levels,duration):
    if len(levels)<10 or duration<10:
        return []
    base=median(levels)
    smooth=[sum(levels[max(0,i-1):i+2])/len(levels[max(0,i-1):i+2]) for i in range(len(levels))]
    ranked=sorted(range(len(smooth)),key=lambda i:(-smooth[i],i))
    found=[]
    for i in ranked:
        if smooth[i]<max(165,base*1.45,base+110):break
        start=max(0,i-9)
        end=min(duration,i+15)
        if end-start<10:continue
        if any(start<b+4 and end>a-4 for a,b in found):continue
        found.append((start,end))
        if len(found)>=3:break
    return sorted(found)

def moments(path,duration):
    if not 10<=duration<=MAX_SECONDS:raise ValueError('Escolha um vídeo de 10 segundos a 30 minutos.')
    cmd=['nice','-n','12','ffmpeg','-nostdin','-v','error','-threads','1','-i',str(path),'-map','0:a:0',
         '-vn','-t',str(MAX_SECONDS),'-ar',str(BLOCK),'-ac','1','-c:a','pcm_s16le','-f','s16le','pipe:1']
    try:b=subprocess.check_output(cmd,stderr=subprocess.DEVNULL,timeout=90)
    except (OSError, subprocess.SubprocessError) as e:raise ValueError('Não foi possível analisar o áudio desse vídeo.') from e
    if len(b)>MAX_SECONDS*BLOCK*2:raise ValueError('O áudio excede o limite de análise.')
    a=array('h',b[:len(b)//2*2])
    if sys.byteorder!='little':a.byteswap()
    levels=[]
    for i in range(0,len(a),BLOCK):
        chunk=a[i:i+BLOCK]
        levels.append(math.sqrt(sum(x*x for x in chunk)/len(chunk)))
    return picks(levels,duration)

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
    if not slices:raise ValueError('Não encontrei picos claros no áudio. O arquivo ficou intacto.')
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
