"""CortaLive 2.7: complete streamer window on top; uncropped gameplay below."""
from __future__ import annotations
import json, subprocess, statistics, os

def video_size(source):
    p=subprocess.run(['ffprobe','-v','error','-select_streams','v:0',
        '-show_entries','stream=width,height','-of','json',str(source)],
        capture_output=True,text=True,timeout=15,check=True)
    stream=json.loads(p.stdout).get('streams') or []
    if not stream:raise ValueError('Vídeo não possui faixa de imagem')
    return int(stream[0]['width']),int(stream[0]['height'])

def stacked_bands(source):
    """Locate an already-edited vertical video with a central streamer window."""
    w,h=video_size(source)
    if h<=w*1.32:return None
    rw,rh=180,320
    p=subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-nostdin',
      '-i',str(source),'-t','14','-vf',f'fps=1/3,scale={rw}:{rh},format=gray',
      '-frames:v','5','-f','rawvideo','pipe:1'],capture_output=True,timeout=35)
    if p.returncode:return None
    n=rw*rh
    frames=[p.stdout[i:i+n] for i in range(0,len(p.stdout),n)
            if len(p.stdout[i:i+n])==n]
    if len(frames)<3:return None
    scores={}
    for y in range(1,rh):
        values=[]
        for f in frames:
            before=(y-1)*rw;after=y*rw
            values.append(sum(abs(f[after+x]-f[before+x]) for x in range(9,rw-9))/(rw-18))
        scores[y]=statistics.median(values)
    def peak(lo,hi):
        return max(range(round(lo*rh),round(hi*rh)),key=lambda y:scores[y])
    a=peak(.105,.32);b=peak(.33,.60)
    if scores[a]<36 or scores[b]<23 or not .12<(b-a)/rh<.38:return None
    return round(a/rh,5),round(b/rh,5)

def _panel(src,name,w,h,ambient=True):
    """The foreground is always fully contained: never zoom or crop the user content.
    Blurred background fills unused space for a seamless 9:16 composition.
    """
    if not ambient:
        return (f'[{src}]scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos,'
                f'pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=0x102233,setsar=1[{name}]')
    return (f'[{src}]split=2[{name}bgsource][{name}fgsource];'
            f'[{name}bgsource]scale={w}:{h}:force_original_aspect_ratio=increase:flags=bilinear,'
            f'crop={w}:{h},boxblur=6:1[{name}bg];'
            f'[{name}fgsource]scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos,'
            f'setsar=1[{name}fg];'
            f'[{name}bg][{name}fg]overlay=(W-w)/2:(H-h)/2:format=auto,format=yuv420p[{name}]')

def filter_graph(source,camera=None,width=720,with_logo=False,with_subtitles=False):
    fast=os.environ.get("CORTALIVE_RENDER_FAST","0")=="1"
    w,h=video_size(source)
    width=1080 if int(width)>=1080 else 720 if int(width)>=720 else 540
    height=width*16//9
    upper=(round(height*.40)//2)*2
    lower=height-upper
    if h>w*1.32:
        # Portrait input: replace top only when a *complete* webcam rectangle
        # and the bottom-panel boundary have both been confidently located.
        # Never regenerate the bottom panel from a crop.
        from .legacy_top_v29 import detect_existing_top
        legacy=detect_existing_top(source)
        if legacy:
            x,y,cw,ch,cut=legacy
            top_h=max(2,round((cut/h*height)/2)*2)
            focus=.75 if x < w*.1 else .25
            graph=(f'[0:v]split=2[keep][camraw];'
                   f'[keep]scale={width}:{height}:flags=lanczos,setsar=1[base];'
                   f'[camraw]crop={cw}:{ch}:{x}:{y},'
                   f'scale={width}:{top_h}:force_original_aspect_ratio=increase:flags=lanczos,'
                   f'crop={width}:{top_h}:(iw-ow)*{focus:.2f}:(ih-oh)/2[top];'
                   f'[base][top]overlay=0:0:format=auto,format=yuv420p[pre]')
        else:
            # Unknown layout: preserve both panels as-is instead of guessing.
            graph=(f'[0:v]scale={width}:{height}:flags=lanczos,'
                   f'setsar=1,format=yuv420p[pre]')
    elif camera and camera[0] in ('left','right'):
        side=camera[0]
        if len(camera)>=7:
            x,y,cw,ch=[float(v) for v in camera[3:7]]
        else:
            # Wide safety frame is intentionally larger than the old cropped-face box.
            cw=.34;ch=.39;x=0. if side=='left' else 1.-cw;y=0.
        cw=max(.17,min(.50,cw));ch=max(.17,min(.62,ch))
        x=max(0.,min(1.-cw,x));y=max(0.,min(1.-ch,y))
        graph=(f'[0:v]split=2[camraw][game];'
               f'[camraw]crop=trunc(iw*{cw:.5f}/2)*2:trunc(ih*{ch:.5f}/2)*2:'
               f'trunc(iw*{x:.5f}/2)*2:trunc(ih*{y:.5f}/2)*2[cam];'
               f'[cam]scale={width}:{upper}:force_original_aspect_ratio=increase:flags=lanczos,'
               f'crop={width}:{upper}:(iw-ow)/2:(ih-oh)/2,setsar=1[top];'
               f'{_panel("game","bottom",width,lower,ambient=not fast)};'
               f'[top][bottom]vstack=inputs=2,format=yuv420p[pre]')
    else:
        graph=(f'[0:v]scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,'
               f'crop={width}:{height},setsar=1,format=yuv420p[pre]')
    # Reduce the 60fps source before expensive dual-panel scaling and composition.
    graph=graph.replace('[0:v]split=2','[0:v]fps=24,split=2')
    graph=graph.replace('[0:v]scale=','[0:v]fps=24,scale=')
    label='pre'
    if with_logo:
        # The fast layout has a real empty band immediately below the streamer.
        # Place the existing channel logo there, on the right, without touching
        # either the camera panel or the gameplay pixels.
        split_live = bool(fast and h <= w*1.32 and camera and camera[0] in ('left','right'))
        visible_game_h = min(lower, round((width*h/w)/2)*2) if split_live else lower
        middle_gap = (lower-visible_game_h)//2
        if split_live and middle_gap >= round(width*.10):
            logo_side = max(2, min(round(width*.30), round(middle_gap*.94)))
            margin = round(width*.028)
            logo_x = width-logo_side-margin
            logo_y = upper+(middle_gap-logo_side)//2
            # The official file has a black background, so key out only its
            # near-black pixels for a clean transparent mark on the navy band.
            graph+=(f';movie=logo.png,format=rgba,'
                    f'colorkey=0x000000:0.10:0.06,scale={logo_side}:{logo_side}[logo];'
                    f'[{label}][logo]overlay={logo_x}:{logo_y}:format=auto[branded]')
        else:
            logo_width=round(width*.195);margin=round(width*.024)
            graph+=(f';movie=logo.png,format=rgba,scale={logo_width}:-2[logo];'
                    f'[{label}][logo]overlay=W-w-{margin}:{margin}:format=auto[branded]')
        label='branded'
    return graph+(f';[{label}]ass=subtitles.ass[out]' if with_subtitles
                  else f';[{label}]null[out]')
