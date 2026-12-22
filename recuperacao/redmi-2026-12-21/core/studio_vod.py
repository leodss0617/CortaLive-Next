"""Bounded, local-only highlights for a user-imported video."""
from array import array
from dataclasses import replace
from pathlib import Path
import json, math, shutil, subprocess, sys, tempfile, wave
from statistics import median
from . import dynamic_layout
from .layout_v3 import video_size
from .webcam_rect_v27 import detect

BLOCK=8000
MAX_SECONDS=1800
WINDOW=20
VISUAL_VERSION=2
ASSETS=Path(__file__).resolve().parents[1]/"assets"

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

def directory(studio,pid,*,legacy=False):
    suffix='cortes-de-video' if legacy else 'cortes-de-video-visual-v2'
    return studio.folder(pid)/suffix

def existing(studio,pid,*,current_only=False):
    file=directory(studio,pid)/'cortes.json'
    if file.is_file():
        return json.loads(file.read_text())
    if current_only:
        return None
    prior=directory(studio,pid,legacy=True)/'cortes.json'
    return json.loads(prior.read_text()) if prior.is_file() else None

def output_file(studio,pid,result,index):
    return directory(studio,pid,legacy=result.get('visual_version')!=VISUAL_VERSION)/f'corte-{index}.mp4'

def _visual_plan(source,start,duration):
    width,height=video_size(source)
    if min(width,height)<2:
        raise ValueError('Não foi possível identificar o tamanho do vídeo.')
    candidates=[]
    if width>=height:
        window=min(8,duration)
        for offset in sorted(set((0.,(duration-window)/2,duration-window))):
            candidate=detect(source,start=start+offset,duration=window)
            if candidate and len(candidate)>=7 and candidate[6]>0:
                x,y,w,h=candidate[3:7]
                if 1.28<=w*width/(h*height)<=2.6 and w*h<=.18 and not any(max(abs(a-b) for a,b in zip(candidate[3:7],c[3:7]))<.035 for c in candidates):
                    candidates.append(candidate)
    plan=dynamic_layout.analyze(source,start,duration,candidates)
    # Do not crop a group to an incidental face. Without an inset, group and
    # wide/uncertain shots keep the original composition on the portrait canvas.
    if width<height:
        plan=[dynamic_layout.Scene(0,duration,'content',preserve=True)]
    else:
        plan=[replace(sc,mode='content',preserve=True)
              if not sc.camera and (sc.mode in ('group','content') or len(sc.faces)>1) else sc
              for sc in plan]
    if not plan:
        raise ValueError('Não foi possível enquadrar este trecho.')
    return width,height,plan

def _render_visual(source,start,duration,out,scratch):
    # Analyze a short-GOP copy at reduced resolution to avoid repeatedly
    # decoding the full-size source on Android. Export always uses the original.
    proxy=scratch/'analise.mp4'
    subprocess.run(['nice','-n','12','ffmpeg','-v','error','-nostdin','-y','-threads','2',
        '-ss',f'{start:.6f}','-i',str(source),'-t',f'{duration:.6f}','-an',
        '-vf','fps=8,scale=640:-2:flags=fast_bilinear,setsar=1',
        '-c:v','libx264','-preset','ultrafast','-crf','20','-g','16','-threads','2',
        '-pix_fmt','yuv420p',str(proxy)],check=True,capture_output=True,timeout=max(90,round(duration*2.5)))
    _,_,plan=_visual_plan(proxy,0.,duration)
    width,height=video_size(source)
    dynamic_layout.make_brand(ASSETS,scratch,plan,'CLIPESDSS',None)
    frame=ASSETS/'molduras'/'03-brasa.png'
    seam=ASSETS/'molduras'/'03-brasa-seam.png'
    shutil.copyfile(frame,scratch/'moldura-frame.png')
    shutil.copyfile(seam,scratch/'moldura-seam.png')
    # Same approved Brasa art and seam position as the live renderer.
    graph=dynamic_layout.graph(plan,width,height,subtitles=False,brand=False)
    graph=graph.removesuffix('[out]')+'[picture]'
    label='picture'
    positions=[dynamic_layout.band_position(sc) for sc in plan]
    if any(y<dynamic_layout.HEIGHT-dynamic_layout.BAND for y in positions):
        yy=[y if y<dynamic_layout.HEIGHT-dynamic_layout.BAND else -48 for y in positions]
        expr=str(yy[-1])
        for sc,y in reversed(list(zip(plan[:-1],yy[:-1]))):
            expr=f'if(lt(t,{sc.end:.6f}),{y},{expr})'
        graph+=f";movie=moldura-seam.png,format=rgba[mseam];[{label}][mseam]overlay=0:'{expr}':format=auto:eof_action=repeat[seamed]"
        label='seamed'
    graph+=f';movie=moldura-frame.png,format=rgba[mframe];[{label}][mframe]overlay=0:0:format=auto:eof_action=repeat[framed];[framed]ass=dynamic-labels.ass[out]'
    cmd=['nice','-n','12','ffmpeg','-v','error','-nostdin','-y','-threads','2',
         '-ss',f'{start:.6f}','-i',str(source),'-t',f'{duration:.6f}',
         '-filter_complex_threads','2','-filter_complex',graph,
         '-map','[out]','-map','0:a:0','-r','24','-c:v','libx264','-preset','ultrafast',
         '-crf','23','-threads','2','-pix_fmt','yuv420p',
         '-c:a','aac','-b:a','128k','-movflags','+faststart',str(out)]
    subprocess.run(cmd,cwd=scratch,timeout=max(180,round(duration*6)),check=True,capture_output=True)
    check=subprocess.check_output(['ffprobe','-v','error','-show_entries',
        'stream=codec_type,width,height:format=duration','-of','json',str(out)],timeout=15)
    info=json.loads(check)
    if (not any(x.get('width')==720 and x.get('height')==1280 for x in info['streams'])
        or not any(x.get('codec_type')=='audio' for x in info['streams'])
        or abs(float(info['format']['duration'])-duration)>.55):
        raise ValueError('A saída do corte está incompleta.')
    return [sc.mode for sc in plan]

def generate(studio,project,media_id,notify=lambda *_:None):
    source,meta=studio.media(project,media_id)
    if meta['kind']!='video' or not meta['audio']:
        raise ValueError('Escolha um vídeo com áudio para analisar.')
    folder=directory(studio,project['id'])
    previous=existing(studio,project['id'])
    if previous is not None:
        if previous['media']!=media_id:raise ValueError('Crie outro projeto para analisar um vídeo diferente.')
        if previous.get('visual_version')==VISUAL_VERSION:return previous
    if folder.exists():raise ValueError('Já há uma saída gerada neste projeto.')
    slices=[(c['start'],c['end']) for c in previous['clips']] if previous else moments(source,meta['duration'])
    if not slices or len(slices)>3 or any(not 0<=a<b<=meta['duration']+.05 for a,b in slices):
        raise ValueError('Os limites dos cortes não são válidos.')
    stages=Path(tempfile.mkdtemp(prefix='.cortes-vod-',dir=folder.parent))
    clips=[]
    try:
        for i,(start,end) in enumerate(slices,1):
            name=f'corte-{i}.mp4'
            notify('rendering',i)
            with tempfile.TemporaryDirectory(prefix='.visual-',dir=stages) as scratch:
                _render_visual(source,start,end-start,stages/name,Path(scratch))
            clips.append({'index':i,'start':start,'end':end,'name':name})
        result={'media':media_id,'clips':clips,'visual_version':VISUAL_VERSION}
        (stages/'cortes.json').write_text(json.dumps(result))
        stages.rename(folder)
        return result
    finally:
        if stages.is_dir():shutil.rmtree(stages)
