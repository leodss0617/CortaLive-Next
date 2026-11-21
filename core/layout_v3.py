"""Compose a vertical clip with the complete webcam and original content."""
from __future__ import annotations
import json, math, subprocess, statistics
from pathlib import Path

BRAND_STRIP = Path(__file__).resolve().parent.parent / "assets" / "brand_strip.png"
# Native aspect ratio of brand_strip.png.
BRAND_WIDTH, BRAND_HEIGHT = 1080, 272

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

def _panel(src,name,w,h):
    """Contain the foreground and fill its margins with a blurred copy."""
    return (f'[{src}]split=2[{name}bgsource][{name}fgsource];'
            f'[{name}bgsource]scale={w}:{h}:force_original_aspect_ratio=increase:flags=bilinear,'
            f'crop={w}:{h},boxblur=12:2,setsar=1[{name}bg];'
            f'[{name}fgsource]scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos,'
            f'setsar=1[{name}fg];'
            f'[{name}bg][{name}fg]overlay=(W-w)/2:(H-h)/2:format=auto,format=yuv420p[{name}]')


def _camera_crop(camera,w,h):
    if len(camera)>=7:
        x,y,cw,ch=map(float,camera[3:7])
    else:
        cw,ch=.34,.39
        x,y=(0 if camera[0]=='left' else 1-cw),0

    # Round inward for chroma alignment. Expanding rounded edges would
    # introduce pixels outside the measured webcam window.
    left=2*math.ceil(max(0,x)*w/2-1e-8)
    top=2*math.ceil(max(0,y)*h/2-1e-8)
    right=2*math.floor(min(1,x+cw)*w/2+1e-8)
    bottom=2*math.floor(min(1,y+ch)*h/2+1e-8)
    if right-left<2 or bottom-top<2:
        raise ValueError('Moldura de webcam inválida')
    return f'crop={right-left}:{bottom-top}:{left}:{top}'


def filter_graph(source,camera=None,width=720,with_logo=False,with_subtitles=False):
    w,h=video_size(source)
    width=1080 if int(width)>=1080 else 720 if int(width)>=720 else 540
    height=width*16//9
    split_live = h<=w*1.32 and camera and camera[0] in ('left','right')
    brand_strip = split_live and with_logo and BRAND_STRIP.is_file()

    if h>w*1.32:
        # Preserve the bottom of an already composed portrait clip.
        from .legacy_top_v29 import detect_existing_top
        legacy=detect_existing_top(source)
        if legacy:
            x,y,cw,ch,cut=legacy
            top_h=max(2,round((cut/h*height)/2)*2)
            graph=(f'[0:v]fps=24,split=2[keep][camraw];'
                   f'[keep]scale={width}:{height}:flags=lanczos,setsar=1[base];'
                   f'[camraw]crop={cw}:{ch}:{x}:{y}[cam];'
                   f'{_panel("cam","top",width,top_h)};'
                   f'[base][top]overlay=0:0:format=auto,format=yuv420p[pre]')
        else:
            graph=(f'[0:v]fps=24,scale={width}:{height}:flags=lanczos,'
                   f'setsar=1,format=yuv420p[pre]')
    elif split_live:
        upper=round(height*.40/2)*2
        lower=height-upper
        if brand_strip:
            band=round(width*BRAND_HEIGHT/BRAND_WIDTH/2)*2
            # Reserve contiguous space for the original frame below the strip.
            # For narrow inputs keep at least 40% of the height for the webcam.
            lower=min(lower-band, math.ceil(width*h/w/2)*2)
            upper=height-band-lower

        graph=(f'[0:v]fps=24,split=2[camraw][game];'
               f'[camraw]{_camera_crop(camera,w,h)}[cam];'
               f'{_panel("cam","top",width,upper)};'
               f'{_panel("game","bottom",width,lower)};')
        if brand_strip:
            graph+=(f'movie=brand_strip.png,scale={width}:{band}:flags=lanczos,'
                    f'setsar=1,format=yuv420p[brandstrip];'
                    f'[top][brandstrip][bottom]vstack=inputs=3[pre]')
        else:
            graph+='[top][bottom]vstack=inputs=2[pre]'
    else:
        graph=(f'[0:v]fps=24,scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,'
               f'crop={width}:{height},setsar=1,format=yuv420p[pre]')

    label='pre'
    if with_logo and not brand_strip:
        logo_width=round(width*.195)
        margin=round(width*.024)
        graph+=(f';movie=logo.png,format=rgba,scale={logo_width}:-2[logo];'
                f'[{label}][logo]overlay=W-w-{margin}:{margin}:format=auto[branded]')
        label='branded'
    return graph+(f';[{label}]ass=subtitles.ass[out]' if with_subtitles
                  else f';[{label}]null[out]')
