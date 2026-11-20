"""Stable vertical 9:16 reaction layout for source lives and already stacked clips."""
from __future__ import annotations
import json
import statistics
import subprocess
from pathlib import Path

def video_size(source):
    p=subprocess.run(
        ['ffprobe','-v','error','-select_streams','v:0',
         '-show_entries','stream=width,height','-of','json',str(source)],
        capture_output=True,text=True,timeout=15,check=True)
    streams=json.loads(p.stdout).get('streams') or []
    if not streams:raise ValueError('Vídeo sem trilha de imagem')
    return int(streams[0]['width']),int(streams[0]['height'])

def stacked_bands(source):
    """Detect persistent, full-width top/bottom boundaries of a middle camera band."""
    w,h=video_size(source)
    if h <= w*1.32:return None
    rw,rh=180,320
    p=subprocess.run(
        ['ffmpeg','-hide_banner','-loglevel','error','-nostdin',
         '-i',str(source),'-t','14','-vf',f'fps=1/3,scale={rw}:{rh},format=gray',
         '-frames:v','5','-f','rawvideo','pipe:1'],
        capture_output=True,timeout=35)
    if p.returncode:return None
    n=rw*rh
    frames=[p.stdout[i:i+n] for i in range(0,len(p.stdout),n)
            if len(p.stdout[i:i+n])==n]
    if len(frames)<3:return None
    scores={}
    for y in range(1,rh):
        edges=[]
        for f in frames:
            above=(y-1)*rw;below=y*rw
            edges.append(sum(abs(f[below+x]-f[above+x]) for x in range(9,rw-9))/(rw-18))
        scores[y]=statistics.median(edges)
    def peak(low,high):
        return max(range(round(low*rh),round(high*rh)),
                   key=lambda y:scores[y])
    a=peak(.105,.32)
    b=peak(.33,.60)
    if scores[a]<36 or scores[b]<23 or not .12<(b-a)/rh<.38:return None
    return round(a/rh,5),round(b/rh,5)

def filter_graph(source, camera=None, width=720, with_logo=False, with_subtitles=False):
    """Top webcam and bottom gameplay, never duplicate footage above the camera."""
    w,h=video_size(source)
    width=1080 if int(width)>=1080 else 720
    height=width*16//9
    upper=round(height*.40/2)*2
    lower=height-upper
    if h>w*1.32:
        bands=stacked_bands(source)
        if bands:
            a,b=bands
            # Some old exports contain a black separator beneath the webcam.
            # Skip that narrow band so no black strip survives in the gameplay.
            game_begin=min(.90,b+.035)
            cam_h=b-a
            rest=1-game_begin
            graph=(f'[0:v]split=2[cam][game];'
                f'[cam]crop=iw:trunc(ih*{cam_h:.6f}/2)*2:0:trunc(ih*{a:.6f}/2)*2,'
                f'scale={width}:{upper}:force_original_aspect_ratio=increase:flags=lanczos,'
                f'crop={width}:{upper},setsar=1[top];'
                f'[game]crop=iw:trunc(ih*{rest:.6f}/2)*2:0:trunc(ih*{game_begin:.6f}/2)*2,'
                f'scale={width}:{lower}:force_original_aspect_ratio=increase:flags=lanczos,'
                f'crop={width}:{lower},setsar=1[bottom];'
                f'[top][bottom]vstack=inputs=2,format=yuv420p[pre]')
        else:
            # Preserve already vertical material; never crop again or duplicate it.
            graph=(f'[0:v]scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,'
                   f'crop={width}:{height},setsar=1,format=yuv420p[pre]')
    elif camera and camera[0] in ('left','right'):
        side=camera[0]
        # Include webcam's complete vertical field, not the old 26% cut that hid the chin.
        cw=.274;ch=.335
        x='0' if side=='left' else f'iw*{1-cw:.3f}'
        y='0'
        # Bias gameplay slightly away from webcam to reduce webcam reappearing below.
        shift=.57 if side=='left' else .43
        ratio=width/lower
        graph=(f'[0:v]split=2[cam][game];'
               f'[cam]crop=trunc(iw*{cw:.3f}/2)*2:trunc(ih*{ch:.3f}/2)*2:{x}:{y},'
               f'scale={width}:{upper}:force_original_aspect_ratio=increase:flags=lanczos,'
               f'crop={width}:{upper},setsar=1[top];'
               f'[game]crop=trunc(ih*{ratio:.6f}/2)*2:ih:'
               f'(iw-ih*{ratio:.6f})*{shift:.3f}:0,'
               f'scale={width}:{lower}:flags=lanczos,setsar=1[bottom];'
               f'[top][bottom]vstack=inputs=2,format=yuv420p[pre]')
    else:
        # Full-screen content with no confirmed streamer camera.
        graph=(f'[0:v]scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,'
               f'crop={width}:{height},setsar=1,format=yuv420p[pre]')
    current='pre'
    if with_logo:
        logo_width=round(width*.20)
        margin=round(width*.024)
        graph+=(f';movie=logo.png,format=rgba,scale={logo_width}:-1[cllogo];'
                f'[{current}][cllogo]overlay=W-w-{margin}:{margin}:format=auto[branded]')
        current='branded'
    graph+=(f';[{current}]ass=subtitles.ass[out]' if with_subtitles
            else f';[{current}]null[out]')
    return graph
