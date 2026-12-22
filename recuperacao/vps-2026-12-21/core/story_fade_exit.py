"""A spoken transition corroborated by a sustained new shot across a deliberate fade."""
import re,math
from .clip_series import norm
VOICE=re.compile(r'\b(?:bora|vamos|hora de) acelerar\b')
UNCERTAIN=re.compile(r'\b(?:sera|talvez|nao|de novo)\b')
def cue(t):
 return isinstance(t,str) and '?' not in t and bool(VOICE.search(norm(t))) and not UNCERTAIN.search(norm(t))
def label(values):
 mean,dark,white,sat,lit=values
 if white>.70 and sat<45 and mean>174:return 'fade'
 if dark>.77 and 9<mean<56 and .005<lit<.25:return 'cabin'
 if 51<mean<165 and dark<.61 and sat>16 and lit>.16:return 'outdoor'
 return None
def stats(frame):
 h,w=frame.shape[:2]; im=frame[round(h*20/135):round(h*125/135),round(w*54/240):round(w*227/240)].astype('int16');g=im.mean(2);s=im.max(2)-im.min(2)
 return (float(g.mean()),float((g<55).mean()),float(((g>172)&(s<48)).mean()),float(s.mean()),float((g>95).mean()))
def fade_exit(spans,frames):
 if len(spans)>50 or len(frames)>28:return None
 seq=sorted((t,x) for t,x in frames if type(t) in (int,float) and math.isfinite(t) and t>=0 and x in ('outdoor','fade','cabin'))
 for t,k in seq:
  if k!='fade':continue
  prior=[u for u,z in seq if t-18<=u<t and z=='outdoor']
  post=[u for u,z in seq if t<u<=t+23 and z=='cabin']
  if len(prior)<3 or prior[-1]-prior[0]<6 or t-prior[-1]>6:continue
  if len(post)<4 or post[0]-t>9 or post[-1]-post[0]<11 or any(b-a>6 for a,b in zip(post,post[1:])):continue
  if any(z=='outdoor' and t<u<post[-1] for u,z in seq):continue
  for a,b,txt in spans:
   if t-10<=a<b<=t+.2 and b-a<=4.5 and cue(txt):
    return t
 return None

def inspect(engine,jid,segments,state,center,available,scratch,cancel_event=None):
 import numpy as np,subprocess,wave
 from . import context_v27
 from .story_single import contiguous,Probe
 left=max(state.left,center-19.);right=min(available,center+31.)
 if center-left<13 or right-center<25:return None
 blocks=[];pos=0.
 for row in segments:
  end=pos+float(row['dur']);blocks.append((pos,end,row.get('connection')));pos=end
  if pos>=right:break
 if not contiguous(blocks,left,right):return None
 parent=(engine.DATA/'sessions'/jid).resolve()
 def args(a,b,name):
  item=context_v27.story_slice(segments,a,b)
  if not item:return None
  files,ofs,duration=item
  if any(p.is_symlink() or not p.resolve(strict=True).is_relative_to(parent) for p in files):return None
  f=scratch/name;f.write_text(''.join("file '"+str(p.resolve()).replace("'","'\\''")+"'\n" for p in files))
  return ['ffmpeg','-v','error','-nostdin','-threads','1','-f','concat','-safe','0','-i',str(f)],ofs,duration
 info=args(left,right,'fade-scenes.txt')
 if info is None:return None
 ff,ofs,dur=info
 try:
  r=subprocess.run(ff+['-an','-frames:v','650','-vf',f'trim=start={ofs:.6f}:duration={dur:.6f},setpts=PTS-STARTPTS,fps=12:start_time=0,scale=80:45','-pix_fmt','rgb24','-threads','1','-f','rawvideo','pipe:1'],capture_output=True,timeout=26)
 except subprocess.TimeoutExpired:return None
 size=80*45*3
 if r.returncode or len(r.stdout)%size or (cancel_event and cancel_event.is_set()):return None
 classified=tuple((float(i//size)/12,label(stats(np.frombuffer(r.stdout[i:i+size],np.uint8).reshape(45,80,3))))
                  for i in range(0,len(r.stdout),size))
 for t,k in classified:
  if k!='fade' or abs((left+t)-center)>12:continue
  kept=[];last={}
  for u,z in classified:
   if z is None or not t-19<=u<=t+24:continue
   if z in last and u-last[z]<(1.0 if z=='fade' else 3.):continue
   kept.append((u,z));last[z]=u
  if len(kept)>28:continue
  a=max(left,left+t-14);b=min(right,left+t+4)
  snd=args(a,b,'fade-speech.txt')
  if snd is None:continue
  ff,ofs,dur=snd;wav=scratch/'fade-voice.wav'
  try:r=subprocess.run(ff+['-y','-ss',f'{ofs:.6f}','-t',f'{dur:.6f}','-vn','-ac','1','-ar','16000',str(wav)],capture_output=True,timeout=15)
  except subprocess.TimeoutExpired:continue
  if r.returncode or not wav.is_file():continue
  with wave.open(str(wav),'rb') as f:
   if (f.getnchannels(),f.getframerate(),f.getsampwidth())!=(1,16000,2) or abs(f.getnframes()/16000-dur)>.2:continue
  v=engine.transcribe(wav,jid=jid,cancel_event=cancel_event,story_words=True)
  if engine.TRANSCRIPTION_LAST_ERROR or (cancel_event and cancel_event.is_set()):return None
  spans=[]
  for x,y,text,*extra in v:
   if cue(text) and y-x<=4.5:spans.append((a-left+x,a-left+y,text))
   elif extra:
    words=extra[0]
    if isinstance(words,(tuple,list)):
     # Retain exact timed relevant words only, not coarse or invented endpoints.
     for u,vv,speech in zip(words,words[1:],words[2:]):
      group=(u,vv,speech)
      try:
       lo=float(group[0][0]);hi=float(group[-1][1]);words=' '.join(w[2] for w in group)
       if cue(words) and 0<hi-lo<=4.5:spans.append((a-left+lo,a-left+hi,words))
      except (IndexError,TypeError,ValueError):continue
  end=fade_exit(spans,kept)
  if end is not None:return Probe(left,right,tuple(spans),tuple(kept))
 return None
