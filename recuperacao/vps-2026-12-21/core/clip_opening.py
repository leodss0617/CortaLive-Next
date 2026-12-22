"""Compare the original start with an evidence-backed, still and silent head trim."""
from array import array
import math
from pathlib import Path
import sys
import time
import wave
from .moment_preview import DEPENDENT, language, run

MAX_TRIM=2.4
MIN_DURATION=15.
MIN_GAIN=1.1
PLAY_IN=.42
FPS=8
W,H=96,54
FRAME=W*H


def proposed_head(lines,duration,editorial=None):
    if not lines or not math.isfinite(duration):return 0.
    try:
        first=min(lines,key=lambda line:float(line[0]))
        start,end,phrase=float(first[0]),float(first[1]),first[2]
    except (TypeError,ValueError,IndexError,OverflowError):return 0.
    if (not (MIN_GAIN+PLAY_IN<=start<=MAX_TRIM+PLAY_IN+.12) or not math.isfinite(end) or end<=start
        or not isinstance(phrase,str) or DEPENDENT.search(phrase) or language(phrase)<2.):return 0.
    aim=min(MAX_TRIM,math.floor((start-PLAY_IN)*10)/10.)
    if aim<MIN_GAIN or duration-aim<MIN_DURATION:return 0.
    if isinstance(editorial,dict):
        times=[editorial.get('start_seconds')]
        evidence=editorial.get('evidence')
        if isinstance(evidence,list):
            times.extend(x.get('start_seconds') for x in evidence if isinstance(x,dict))
        if any(type(t) in (int,float) and 0<=t<aim+.15 for t in times):return 0.
    return aim


def quiet_head(wav,seconds):
    try:
        with wave.open(str(wav),'rb') as f:
            if (f.getnchannels(),f.getsampwidth(),f.getframerate())!=(1,2,16000):return False
            n=math.ceil(seconds*16000);raw=f.readframes(n)
    except (OSError,EOFError,wave.Error):return False
    if len(raw)!=n*2:return False
    pcm=array('h');pcm.frombytes(raw)
    if sys.byteorder!='little':pcm.byteswap()
    return max(map(abs,pcm),default=0)<=260 and sum(x*x for x in pcm)<=70**2*n


def still_head(data,seconds):
    if not data or len(data)%FRAME:return False
    frames=[data[i:i+FRAME] for i in range(0,len(data),FRAME)]
    n=math.ceil(seconds*FPS)+1
    if len(frames)<n:return False
    first=frames[0]
    # Black/missing video and a short or noisy observation prove nothing.
    if len(set(first))<12 or not 18<=sum(first)/FRAME<=235:return False
    for frame in frames[1:n]:
        delta=[abs(a-b) for a,b in zip(first,frame)]
        if sum(delta)>.65*FRAME or sum(d>=11 for d in delta)>max(3,.0015*FRAME):return False
    return True


def choose_opening(src,wav,lines,start,duration,editorial=None,stop=lambda:False):
    delta=proposed_head(lines,duration,editorial)
    if not delta or stop() or not quiet_head(wav,delta):return 0.
    deadline=time.monotonic()+5
    def remaining():return 0. if stop() else deadline-time.monotonic()
    frames=run(['ffmpeg','-v','error','-nostdin','-filter_threads','1','-threads','1',
                '-ss',f'{start:.6f}','-i',str(src),'-t',f'{delta+.24:.3f}',
                '-an','-vf',f'fps={FPS},scale={W}:{H}:flags=area,format=gray',
                '-threads','1','-pix_fmt','gray','-f','rawvideo','pipe:1'],remaining)
    return delta if not stop() and still_head(frames,delta) else 0.


def replace_audio_opening(wav,seconds):
    tmp=Path(wav).with_name('speech-opening.wav')
    try:
        with wave.open(str(wav),'rb') as src, wave.open(str(tmp),'wb') as dest:
            dest.setparams(src.getparams()._replace(nframes=0))
            src.setpos(round(seconds*src.getframerate()))
            while True:
                block=src.readframes(32768)
                if not block:break
                dest.writeframesraw(block)
        tmp.replace(wav)
        return True
    except (OSError,EOFError,ValueError,wave.Error):return False
    finally:
        try:tmp.unlink(missing_ok=True)
        except OSError:pass


def shifted_context(scenes,delta,duration):
    from .dynamic_layout import validate_context
    normalized=[]
    for scene in scenes:
        if scene['end']<=delta:continue
        normalized.append(dict(scene,start=max(0.,scene['start']-delta),end=min(duration,scene['end']-delta)))
    return validate_context(normalized,duration)


def checked_remote_opening(value,duration):
    if type(value) not in (int,float) or not math.isfinite(value):raise ValueError('Abertura remota inválida')
    if value!=0 and not (MIN_GAIN<=value<=MAX_TRIM and duration-value>=MIN_DURATION):
        raise ValueError('Abertura remota fora da janela')
    if abs(value-round(value,1))>1.e-6:raise ValueError('Abertura remota fora da precisão')
    return round(value,1)
