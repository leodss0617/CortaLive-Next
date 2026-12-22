import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from uuid import uuid4
from .studio_fx import filters as scene_filters, music_fade_filters
from .studio_canvas import layer_box, output_size, cover_filter
from .studio_titles import add_title_filters, title_events
from .studio_speed import scene_length, scene_speed

def render(store,project,out,size=None,on_progress=lambda p:None):
    rows=project['timeline']
    if not rows:raise ValueError('Adicione uma cena primeiro')
    out=Path(out)
    total=sum(scene_length(c) for c in rows)
    w,h=output_size(project) if size is None else size
    pixel_factor=max(1,(w*h)/(720*1280))
    if shutil.disk_usage(out.parent).free < store.reserve + max(50*1024**2,int(total*2*1024**2*pixel_factor)):
        raise ValueError('Espaço insuficiente para exportar')
    args=['ffmpeg','-hide_banner','-loglevel','error','-nostdin','-y','-filter_complex_threads','1','-filter_threads','1']
    args[0:0]=['nice','-n','12']
    graph=[]
    n=0
    def inp(row):
        nonlocal n
        path,meta=store.media(project,row['media'])
        length=row['end']-row['start']
        args.extend(['-threads','1'])
        if meta['kind']=='image':args.extend(['-loop','1','-framerate','24','-t',str(length)])
        else:args.extend(['-ss',str(row['start']),'-t',str(length)])
        args.extend(['-i',str(path)])
        i=n;n+=1
        return i,meta,length
    def video(w,h):
        return f'fps=24,scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p'
    signals=[]
    for j,row in enumerate(rows):
        i,m,_=inp(row)
        rate,d=scene_speed(row),scene_length(row)
        scale_pts=f'settb=AVTB,setpts=(PTS-STARTPTS)/{rate},' if rate!=1 else ''
        tempo=f',asetpts=PTS-STARTPTS,atempo={rate}' if rate!=1 else ''
        graph.append(f'[{i}:v]{scale_pts}{cover_filter(row,w,h) or video(w,h)},tpad=stop_mode=clone:stop_duration=0.1,trim=duration={d},setpts=PTS-STARTPTS{scene_filters(rows,j)}[v{j}]')
        if m['audio']:
            graph.append(f'[{i}:a]aformat=sample_rates=48000:channel_layouts=stereo{tempo},apad,atrim=duration={d},asetpts=PTS-STARTPTS[a{j}]')
        else:graph.append(f'anullsrc=r=48000:cl=stereo,atrim=duration={d}[a{j}]')
        signals.append(f'[v{j}][a{j}]')
    graph.append(f'{"".join(signals)}concat=n={len(rows)}:v=1:a=1[basev][basea]')
    prev='basev'
    for j,row in enumerate(project['layers']):
        i,m,d=inp(row)
        at=row['at']
        x,y,bw,bh=layer_box(row,w,h)
        if 'size' in row:
            layer_video=(f'fps=24,scale={bw}:{bh}:force_original_aspect_ratio=decrease:force_divisible_by=2,'
                         f'format=rgba,pad={bw}:{bh}:(ow-iw)/2:(oh-ih)/2:color=black@0,setsar=1,format=yuva420p')
        else:
            layer_video=video(w,h)
        graph.append(f'[{i}:v]{layer_video},setpts=PTS-STARTPTS+{at}/TB[overlay{j}]')
        graph.append(f"[{prev}][overlay{j}]overlay=x={x}:y={y}:eof_action=pass:repeatlast=0:enable='gte(t,{at})*lt(t,{at+d})'[merged{j}]")
        prev=f'merged{j}'
    graph.append(f'[basea]volume={project["voice"]}[voice]')
    audio='voice'
    if project['music']:
        row=project['music']
        i,m,d=inp(row)
        delay=round(row['at']*1000)
        graph.append(f'[{i}:a]aformat=sample_rates=48000:channel_layouts=stereo,volume={row["volume"]}{music_fade_filters(row)},adelay={delay}:all=1[music]')
        graph.append('[voice][music]amix=inputs=2:duration=first:dropout_transition=0:normalize=0,alimiter=limit=.95[mix]')
        audio='mix'
    temp=out.with_name('.'+uuid4().hex+'.mp4')
    text_dir=None
    try:
        titles=title_events(rows)
        if titles:
            text_dir=tempfile.TemporaryDirectory(prefix='cortalive-title-')
            prev=add_title_filters(graph,prev,titles,Path(text_dir.name),w,h)
        args.extend(['-filter_complex',';'.join(graph),'-map',f'[{prev}]','-map',f'[{audio}]','-t',str(total),'-c:v','libx264','-threads','2','-preset','ultrafast','-crf','21','-c:a','aac','-b:a','160k','-movflags','+faststart','-progress','pipe:1',str(temp)])
        with tempfile.TemporaryFile() as err:
            proc=subprocess.Popen(args,stdout=subprocess.PIPE,stderr=err,text=True)
            try:
                for line in proc.stdout:
                    if line.startswith('out_time_us=') and line[12:].strip().isdigit():
                        on_progress(min(99,int(int(line[12:])/(total*10000))))
                if proc.wait():
                    err.seek(0)
                    raise ValueError('Falha ao gerar o MP4: '+err.read(400).decode('utf-8','replace').strip())
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
                proc.stdout.close()
        if temp.stat().st_size<512:raise ValueError('MP4 incompleto')
        temp.replace(out)
        on_progress(100)
    finally:
        temp.unlink(missing_ok=True)
        if text_dir is not None:text_dir.cleanup()

