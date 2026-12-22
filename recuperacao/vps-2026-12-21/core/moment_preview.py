"""Bounded, offline A/B review before encoding an automatic highlight."""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
import wave
from array import array
from pathlib import Path

RATE=16000
PIXELS=72*44
MAX_PREVIEWS=3
BUDGET=36.
CLOSURE=re.compile(r'\b(ganhou|ganhamos|perdeu|acabou|conseguiu|consegui|virou|resultado|resolvido|deu certo|não deu|é isso|era isso|eu falei|meu deus)\b',re.I)
HOOK=re.compile(r'\b(olha|repara|sabia|sabiam|espera|conseguiu|virada|aconteceu|por que|como assim|não acredito)\b',re.I)
DEPENDENT=re.compile(r'^\s*(e aí|aí|por isso|como eu disse|então ele|então ela|isso que eu|mas ele|mas ela)\b',re.I)
FILLER={'ah','ahn','eh','hã','né','tipo','hum','mano','aí','assim','cara','galera'}

def points(segments,left,right,anchor):
    """Sample the actual opening, highlight and payoff without decoding the full video."""
    result=[]
    for role,start,span in (
        ('hook',left,6.),('action',max(left,anchor-2),4.),
        ('end',max(left+1,right-7),7.)):
        stop=min(right,start+span)
        position=0.
        ranges=[]
        for item in segments:
            end=position+float(item['dur'])
            a,b=max(position,start),min(end,stop)
            if b-a>=.7 and item.get('connection')!='unavailable':
                path=Path(item['path'])
                if path.is_file():
                    try:st=path.stat()
                    except OSError:st=None
                    if st is not None:
                        ranges.append((str(path),round(a-position,3),round(b-a,3),st.st_size,st.st_mtime_ns))
            position=end
            if position>=stop:break
        if ranges:result.append((role,tuple(ranges)))
    return tuple(result)

def run(cmd,remaining,timeout=4):
    wait=min(timeout,remaining())
    if wait<.25:return None
    try:
        with subprocess.Popen(cmd,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                              env={**os.environ,'HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1'}) as proc:
            limit=time.monotonic()+wait
            try:
                while min(limit-time.monotonic(),remaining())>.05:
                    try:
                        out,_=proc.communicate(timeout=.2)
                        return out if proc.returncode==0 else None
                    except subprocess.TimeoutExpired:continue
            finally:
                if proc.poll() is None:
                    proc.kill();proc.communicate()
    except (OSError,subprocess.SubprocessError):return None
    return None

def read_sample(chunk,remaining,need_audio):
    path,start,duration,size,mtime=chunk
    p=Path(path)
    try:
        st=p.stat()
        if st.st_size!=size or st.st_mtime_ns!=mtime or p.is_symlink():return b'',b''
    except OSError:return b'',b''
    base=['ffmpeg','-v','error','-nostdin','-filter_threads','1','-threads','1']
    source=['-ss',str(start),'-i',path,'-t',str(duration)]
    filters='scale=96:54:flags=fast_bilinear,format=gray,crop=72:44:12:5'
    def visual_frames(mode,filt):
        return run(base+['-skip_frame',mode]+source+['-an','-vf',filt,'-fps_mode','passthrough',
                   '-threads','1','-pix_fmt','gray','-f','rawvideo','pipe:1'],remaining)
    video=visual_frames('nokey',filters)
    if len(video or b'')<PIXELS*2 and remaining()>2.:
        video=visual_frames('noref','fps=2,'+filters) or video
    audio=run(base+source+['-vn','-ac','1','-ar',str(RATE),'-f','s16le','pipe:1'],remaining) if need_audio else None
    return video or b'',audio or b''

def visual(raw):
    frames=[raw[i:i+PIXELS] for i in range(0,len(raw)-PIXELS+1,PIXELS)]
    if len(frames)<2:return None
    nonblank=[f for f in frames if len(set(f[::8]))>=7 and 13<sum(f[::8])/len(f[::8])<247]
    motion=[]
    for a,b in zip(nonblank,nonblank[1:]):
        motion.append(sum(abs(x-y) for x,y in zip(a[::4],b[::4]))/(PIXELS//4*255))
    median=sorted(motion)[len(motion)//2] if motion else 0.
    return len(nonblank)/len(frames),min(1.,4.*median)

def audible(raw):
    pcm=array('h')
    pcm.frombytes(raw[:len(raw)//2*2])
    if sys.byteorder!='little':pcm.byteswap()
    windows=[]
    for i in range(0,len(pcm)-1600,3200):
        chunk=pcm[i:i+1600:4]
        windows.append(math.sqrt(sum(x*x for x in chunk)/len(chunk))>210)
    return sum(windows)/len(windows) if windows else None

def language(text,ending=False):
    words=re.findall(r'\b[^\W_]+\b',unicodedata.normalize('NFC',text.lower()))
    content=[w for w in words if w not in FILLER]
    if len(content)<4 or len(set(content))/len(content)<.53:return 0.
    signal=min(4.,len(set(content))/3)
    if ending:
        return signal+(5. if CLOSURE.search(text) else 0.)-(3. if re.search(r'\b(e aí|mas|porque|só que)\s*[.,…]*$',text,re.I) else 0.)
    return signal+(4. if HOOK.search(text) else 0.)-(3. if DEPENDENT.search(text) else 0.)

def local_whisper_path(base):
    names=('models--Systran--faster-whisper-base','snapshots')
    hubs=[Path(base)/'models/huggingface/hub']
    explicit=os.environ.get('HF_HUB_CACHE')
    home=os.environ.get('HF_HOME')
    if explicit:hubs.insert(0,Path(explicit))
    if home:hubs.append(Path(home)/'hub')
    for hub in hubs:
        local=next((p for p in sorted(hub.joinpath(*names).glob('*')) if (p/'model.bin').is_file()),None)
        if local is not None:return local
    return None


def _asr(audio_bins,base,remaining,timed=False):
    """Uses only engines/models already installed, without downloads or network calls."""
    if remaining()<7 or not audio_bins:return {}
    home=Path(os.environ.get('CORTALIVE_PUBLISHER_HOME',Path.home()/'.cortalive-publisher-local'))
    binary=os.environ.get('CORTALIVE_WHISPER_CLI') or (str(home/'bin/whisper-cli') if os.access(home/'bin/whisper-cli',os.X_OK) else shutil.which('whisper-cli'))
    model=Path(os.environ.get('CORTALIVE_WHISPER_CPP_MODEL',home/'models/ggml-base.bin'))
    local=local_whisper_path(base)
    if not (binary and model.is_file()) and local is None:return {}
    with tempfile.TemporaryDirectory(prefix='cortalive-preview-') as d:
        wav=Path(d)/'samples.wav';dest=Path(d)/'words'
        mapping=[];offset=0
        with wave.open(str(wav),'wb') as f:
            f.setparams((1,2,RATE,0,'NONE','not compressed'))
            for key,raw in audio_bins.items():
                if len(raw)<2*RATE:continue
                raw=raw[:(len(raw)//2)*2]
                duration=len(raw)/(2*RATE)
                mapping.append((offset,offset+duration,key))
                f.writeframes(raw+b'\0'*int(.65*2*RATE));offset+=duration+.65
        if not mapping:return {}
        if local is not None and not (binary and model.is_file()):
            raw=run([sys.executable,'-B','-m','core.moment_preview',str(local),str(wav)],remaining,timeout=26)
            if raw is None:return {}
            try:words=json.loads(raw)
            except (ValueError,TypeError):return {}
        else:
            ok=run([binary,'-m',str(model),'-f',str(wav),'-l','pt','-t','2','-ng','-bs','1','-bo','1',
                    '-oj','-of',str(dest)],remaining,timeout=26)
            if ok is None:return {}
            try:
                obj=json.loads(dest.with_suffix('.json').read_text())
                words=[(x['offsets']['from']/1000,x['offsets']['to']/1000,x['text']) for x in obj.get('transcription',[])]
            except (ValueError,OSError,TypeError,KeyError):return {}
        out={}
        for item in words:
            if not isinstance(item,(list,tuple)) or len(item)!=3:continue
            start,end,phrase=item
            if not isinstance(phrase,str) or not all(type(t) in (float,int) and math.isfinite(t) for t in (start,end)) or end<=start:continue
            mid=(start+end)/2
            for a,b,key in mapping:
                if a<=mid<=b:
                    if timed:
                        # Never treat words across the synthetic sample breaks
                        # as real consecutive speech.
                        if a<=start<end<=b:
                            out.setdefault(key,[]).append((start-a,end-a,phrase.strip()))
                    else:out[key]=out.get(key,'')+' '+phrase.strip()
                    break
        return out

def decide(previews,observations,texts):
    """Contrast eligible windows without altering or boosting the saved admission note."""
    if not observations or 0 not in observations:return 0,{}
    # Missing/failed probes never outweigh a fully inspected alternative.
    usable={i:f for i,f in observations.items() if f.get('hook') is not None and f.get('end') is not None}
    if 0 not in usable or len(usable)<2:return 0,{}
    use_words=all((i,'hook') in texts and (i,'end') in texts for i in usable)
    result={}
    for i,metrics in usable.items():
        hv,hm,ha=metrics['hook'];ev,em,ea=metrics['end']
        av,am,_=metrics.get('action') or (0.,0.,None)
        visible=8*(hv+ev-2)+4*hm+2*em+4*am
        coarse=4*(ha-.35) if ha is not None else 0.
        semantic=(language(texts[i,'hook'])+language(texts[i,'end'],True)) if use_words else 0.
        # Keep the incumbent unless measured context beats it by a real margin.
        result[i]=round(.35*(previews[i]['prior']-previews[0]['prior'])+visible+coarse+semantic,3)
    best=max(result,key=lambda i:(result[i],-i))
    return (best if result[best]>=result[0]+1.5 else 0),result

def choose(previews,base,stop=lambda:False,budget=BUDGET):
    deadline=time.monotonic()+budget
    def remaining():return 0. if stop() else deadline-time.monotonic()
    observations={};audio_bins={};cache={}
    for i,option in enumerate(previews[:MAX_PREVIEWS]):
        result={}
        for role,items in option['samples']:
            if remaining()<.5:break
            v=a=b''
            for s in items:
                key=(s,role!='action')
                if key not in cache:cache[key]=read_sample(s,remaining,role!='action')
                x,y=cache[key];v+=x;a+=y
            visual_score=visual(v)
            result[role]=(*visual_score,audible(a)) if visual_score else None
            if a and role!='action':audio_bins[i,role]=a
        observations[i]=result
    words=_asr(audio_bins,base,remaining) if len(observations)>=2 else {}
    if words:
        # Once transcription succeeds, a silent sample is a real negative only
        # if that sample had enough valid PCM to reach the same transcriber.
        for k,raw in audio_bins.items():
            if len(raw)>=2*RATE:words.setdefault(k,'')
    pick,ranks=decide(previews,observations,words)
    return pick,ranks,any(v.strip() for v in words.values())

if __name__=='__main__':
    model,wav=sys.argv[1:]
    from faster_whisper import WhisperModel
    w=WhisperModel(model,device='cpu',compute_type='int8',cpu_threads=2,local_files_only=True)
    segs,_=w.transcribe(wav,language='pt',vad_filter=True,beam_size=1,condition_on_previous_text=False)
    print(json.dumps([(x.start,x.end,x.text) for x in segs if x.avg_logprob>=-.95 and x.no_speech_prob<=.72]))
