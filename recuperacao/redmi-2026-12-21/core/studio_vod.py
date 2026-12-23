import hashlib, json, math, shutil, subprocess, sys, tempfile, wave, re, os
from array import array
from dataclasses import replace
from pathlib import Path
from statistics import median
from . import dynamic_layout, studio_machine_options as mo, machine_review as review
from .layout_v3 import video_size
from .webcam_rect_v27 import detect

BLOCK=8000
MAX_SECONDS=1800
WINDOW=20
VISUAL_VERSION=3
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

def _select(audio,duration,scratch,options=None):
    options=mo.normalize(options)
    pauses=mo.pause_points(audio,BLOCK)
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
        a,b=mo.refine(a,b,anchor,pos,pauses,options['duration'])
        if b-a<9.8 or any(a<y+4 and b>x-4 for x,y in found):continue
        found.append((a,b))
        if len(found)>=options['count']:break
    if found:return sorted(found)
    return [(0.,min(duration,max(30.,min(45.,pos))))]

def moments(path,duration,options=None):
    if not 10<=duration<=MAX_SECONDS:raise ValueError('Escolha um vídeo de 10 segundos a 30 minutos.')
    cmd=['nice','-n','12','ffmpeg','-nostdin','-v','error','-threads','1','-i',str(path),'-map','0:a:0',
         '-vn','-t',str(MAX_SECONDS),'-ar',str(BLOCK),'-ac','1','-c:a','pcm_s16le','-f','s16le','pipe:1']
    try:b=subprocess.check_output(cmd,stderr=subprocess.DEVNULL,timeout=105)
    except (OSError,subprocess.SubprocessError) as e:raise ValueError('Não foi possível analisar o áudio desse vídeo.') from e
    if not b or len(b)>MAX_SECONDS*BLOCK*2:raise ValueError('Não foi possível ler o áudio desse vídeo.')
    a=array('h',b[:len(b)//2*2])
    if sys.byteorder!='little':a.byteswap()
    with tempfile.TemporaryDirectory(prefix='cortalive-audio-') as scratch:
        return _select(a,duration,scratch,options)


def directory(studio,pid,*,legacy=False,version=None,recipe=None):
    version=1 if legacy else (VISUAL_VERSION if version is None else int(version))
    base=studio.folder(pid)
    if version==1:return base/'cortes-de-video'
    if version==2:return base/'cortes-de-video-visual-v2'
    if version!=3 or not re.fullmatch('[a-f0-9]{12}',str(recipe)):raise ValueError('Versão de cortes inválida.')
    return base/('cortes-de-video-visual-v3-'+recipe)

def latest_recipe(studio,pid):
    pointer=studio.folder(pid)/'cortes-v3-atual.json'
    try:r=json.loads(pointer.read_text()).get('recipe')
    except (OSError,ValueError,TypeError):return None
    return r if re.fullmatch('[a-f0-9]{12}',str(r)) else None
def activate(studio,pid,recipe):
    pointer=studio.folder(pid)/'cortes-v3-atual.json'
    fd,name=tempfile.mkstemp(prefix='.vod-pointer-',dir=pointer.parent)
    try:
        with os.fdopen(fd,'w') as f:json.dump({'recipe':recipe},f)
        os.replace(name,pointer)
    finally:
        Path(name).unlink(missing_ok=True)
def existing(studio,pid,*,current_only=False,recipe=None,version=None):
    if version is None or int(version)==3:
        recipe=recipe or latest_recipe(studio,pid)
        if recipe:
            f=directory(studio,pid,version=3,recipe=recipe)/'cortes.json'
            if f.is_file() and not f.is_symlink():return json.loads(f.read_text())
        if current_only or version is not None:return None
    for v in ((2,1) if version is None else (int(version),)):
        if v not in (1,2):return None
        f=directory(studio,pid,version=v)/'cortes.json'
        if f.is_file() and not f.is_symlink():return json.loads(f.read_text())
    return None
def output_file(studio,pid,result,index):
    return directory(studio,pid,version=result.get('visual_version') or 1,recipe=result.get('recipe'))/f'corte-{index}.mp4'


def _visual_plan(source,start,duration,options=None):
    options=mo.normalize(options)
    width,height=video_size(source)
    if min(width,height)<2:
        raise ValueError('Não foi possível identificar o tamanho do vídeo.')
    if options['framing']=='full':return width,height,[dynamic_layout.Scene(0,duration,'content',preserve=True)]
    if options['framing']=='fill' or width<height:return width,height,[dynamic_layout.Scene(0,duration,'content',preserve=False)]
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
    def conservative(s):
        if s.camera:return s
        if s.mode=='group' and len(s.faces)>=2:
            left=min(f[0] for f in s.faces);right=max(f[0]+f[2] for f in s.faces)
            portrait_width=height*720/((1280-96)*width)
            if right-left<portrait_width*.60:return s
        if s.mode in ('group','content') or len(s.faces)>1:return replace(s,mode='content',preserve=True)
        return s
    plan=[conservative(s) for s in plan]
    if not plan:
        raise ValueError('Não foi possível enquadrar este trecho.')
    return width,height,plan


def _render_visual(source,start,duration,out,scratch,options=None):
    options=mo.normalize(options)
    # Analyze a short-GOP copy at reduced resolution to avoid repeatedly
    # decoding the full-size source on Android. Export always uses the original.
    proxy=scratch/'analise.mp4'
    subprocess.run(['nice','-n','12','ffmpeg','-v','error','-nostdin','-y','-threads','2',
        '-ss',f'{start:.6f}','-i',str(source),'-t',f'{duration:.6f}','-an',
        '-vf','fps=8,scale=640:-2:flags=fast_bilinear,setsar=1',
        '-c:v','libx264','-preset','ultrafast','-crf','20','-g','16','-threads','2',
        '-pix_fmt','yuv420p',str(proxy)],check=True,capture_output=True,timeout=max(90,round(duration*2.5)))
    _,_,plan=_visual_plan(proxy,0.,duration,options)
    width,height=video_size(source)
    def encode(plan):
        dynamic_layout.make_brand(ASSETS,scratch,plan,'CLIPESDSS',None)
        frame=ASSETS/'molduras'/'03-brasa.png'
        seam=ASSETS/'molduras'/'03-brasa-seam.png'
        shutil.copyfile(frame,scratch/'moldura-frame.png')
        shutil.copyfile(seam,scratch/'moldura-seam.png')
        # Same approved Brasa art and seam position as the live renderer.
        graph=dynamic_layout.graph(plan,width,height,subtitles=False,brand=False)
        graph=graph.removesuffix('[out]')+'[picture0]'
        label='picture0'
        fx=mo.LOOKS[options['effect']]
        if options['fade']:
            fx=(fx+',' if fx else '')+f'fade=t=in:st=0:d=0.25,fade=t=out:st={max(0.,duration-.25):.3f}:d=0.25'
        if fx:graph+=f';[{label}]'+fx+'[picture]';label='picture'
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
             '-c:a','aac','-b:a','128k']
        if options['fade']:cmd+=['-af',f'afade=t=in:st=0:d=0.15,afade=t=out:st={max(0.,duration-.15):.3f}:d=0.15']
        cmd+=['-movflags','+faststart',str(out)]
        subprocess.run(cmd,cwd=scratch,timeout=max(180,round(duration*6)),check=True,capture_output=True)
        check=subprocess.check_output(['ffprobe','-v','error','-show_entries',
            'stream=codec_type,width,height:format=duration','-of','json',str(out)],timeout=15)
        info=json.loads(check)
        if (not any(x.get('width')==720 and x.get('height')==1280 for x in info['streams'])
            or not any(x.get('codec_type')=='audio' for x in info['streams'])
            or abs(float(info['format']['duration'])-duration)>.55):
            raise ValueError('A saída do corte está incompleta.')

    encode(plan)
    bad,stats=review.review_output(dynamic_layout,proxy,out,0.,duration,plan,width,height,semantic=options['framing']=='smart')
    semantic=stats.get('semantic_plan')
    if bad or semantic:
        plan=semantic if semantic else review.safer_retry(plan,bad)
        encode(plan)
        second,checked=review.review_output(dynamic_layout,proxy,out,0.,duration,plan,width,height,semantic=options['framing']=='smart')
        if second or checked.get('semantic_plan'):
            raise ValueError('O enquadramento ainda não passou pela verificação. Tente Cena inteira.')
        stats=checked
        repaired=True
    else:repaired=False
    return dict(layout=[sc.mode for sc in plan],checked=stats.get('samples',0),uncertain=stats.get('unknown',0),repaired=repaired)


def generate(studio,project,media_id,notify=lambda *_:None,options=None):
    options=mo.normalize(options);recipe=mo.recipe(options)
    source,meta=studio.media(project,media_id)
    if meta['kind']!='video' or not meta['audio']:raise ValueError('Escolha um vídeo com áudio para analisar.')
    folder=directory(studio,project['id'],version=3,recipe=recipe)
    current=existing(studio,project['id'])
    if current and current['media']!=media_id:raise ValueError('Crie outro projeto para analisar um vídeo diferente.')
    cached=existing(studio,project['id'],current_only=True,recipe=recipe)
    if cached:
        activate(studio,project['id'],recipe);return cached
    if folder.exists():raise ValueError('Já há uma saída incompleta neste projeto.')
    if shutil.disk_usage(folder.parent).free<studio.reserve:raise ValueError('Pouco espaço livre para gerar outra versão.')
    slices=moments(source,meta['duration'],options)
    if not slices or len(slices)>options['count'] or any(not 0<=a<b<=meta['duration']+.05 for a,b in slices):
        raise ValueError('Os limites dos cortes não são válidos.')
    stages=Path(tempfile.mkdtemp(prefix='.cortes-vod-',dir=folder.parent));clips=[]
    try:
        for i,(start,end) in enumerate(slices,1):
            if shutil.disk_usage(folder.parent).free<studio.reserve:raise ValueError('Pouco espaço livre para continuar.')
            name=f'corte-{i}.mp4';notify('rendering',i)
            with tempfile.TemporaryDirectory(prefix='.visual-',dir=stages) as scratch:
                check=_render_visual(source,start,end-start,stages/name,Path(scratch),options)
            clips.append(dict(index=i,start=start,end=end,name=name,**check))
        result={'media':media_id,'clips':clips,'visual_version':VISUAL_VERSION,'recipe':recipe,'options':options}
        (stages/'cortes.json').write_text(json.dumps(result,ensure_ascii=False))
        stages.rename(folder);activate(studio,project['id'],recipe)
        return result
    finally:
        if stages.is_dir():shutil.rmtree(stages)
