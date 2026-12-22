"""Heuristic source-aware captions: visual webcam mouth activity, never a certainty.
Do not claim speaker identity when there is no reliable visual evidence.
"""
from __future__ import annotations
import math, statistics, time

def classify(src, lines, camera, start=0.0, *, budget=None, stop=lambda:False):
    """Return (start,end,text,origin); origin streamer, content or unknown."""
    if not lines:
        return []
    if not camera:
        return [(a,b,t,"unknown") for a,b,t in lines]
    try:
        import cv2
        _,cx,cy=camera[:3]
        cap=cv2.VideoCapture(str(src))
        if not cap.isOpened():
            return [(a,b,t,"unknown") for a,b,t in lines]
        # Analyze a small lower-face area rather than gameplay or HUD movement.
        end=max(float(b) for _,b,_ in lines)
        x0=max(0.0,cx-0.045); x1=min(1.0,cx+0.045)
        y0=max(0.0,cy+0.005); y1=min(1.0,cy+0.070)
        samples=[]; previous=None; t=max(0.0,float(start))
        # 2.5 FPS balances limited PC RAM and a usable movement signal.
        deadline=None if budget is None else time.monotonic()+max(0.,budget)
        while t<=float(start)+end+0.3:
            if stop() or (deadline is not None and time.monotonic()>=deadline):break
            cap.set(cv2.CAP_PROP_POS_MSEC,t*1000)
            ok,frame=cap.read()
            if ok:
                h,w=frame.shape[:2]
                roi=frame[int(y0*h):int(y1*h),int(x0*w):int(x1*w)]
                if roi.size:
                    roi=cv2.cvtColor(cv2.resize(roi,(64,48)),cv2.COLOR_BGR2GRAY)
                    if previous is not None:
                        diff=float(cv2.absdiff(previous,roi).mean())
                        samples.append((round(t-start,2),diff))
                    previous=roi
            t+=0.4
        cap.release()
        levels=[v for _,v in samples]
        if len(levels)<4:
            return [(a,b,s,"unknown") for a,b,s in lines]
        baseline=statistics.median(levels)
        spread=statistics.pstdev(levels)
        # A large general webcam movement does not prove speech.
        if spread<0.7:
            return [(a,b,s,"unknown") for a,b,s in lines]
        result=[]
        for a,b,s in lines:
            vals=[v for at,v in samples if a-0.15<=at<=b+0.15]
            if len(vals)<3:
                who="unknown"
            else:
                activity=statistics.median(vals)
                if activity>max(4.5,baseline+spread*1.25):
                    who="streamer"
                elif activity<baseline-spread*0.8 and len(vals)>=4:
                    who="content"
                else:
                    who="unknown"
            result.append((a,b,s,who))
        return result
    except Exception:
        return [(a,b,s,"unknown") for a,b,s in lines]

def make_ass(lines,path):
    """Short readable captions: 2 lines max, safe margins, no bars."""
    import math
    def clean(value):
        return (str(value).replace("\\","").replace("{","(").replace("}",")")
                .replace("\n"," ").replace("\r"," "))
    def split_words(words):
        output=[];chunk=[]
        for word in words:
            if len(word)>19:
                pieces=[word[k:k+19] for k in range(0,len(word),19)]
            else:pieces=[word]
            for piece in pieces:
                text=" ".join(chunk+[piece])
                if chunk and (len(text)>32 or len(chunk)>=4):
                    output.append(chunk);chunk=[piece]
                else:chunk.append(piece)
        if chunk:output.append(chunk)
        return output
    def wrap(text):
        words=text.split()
        lines=[];part=[]
        for word in words:
            if part and len(" ".join(part+[word]))>19:
                lines.append(" ".join(part));part=[word]
            else:part.append(word)
        if part:lines.append(" ".join(part))
        return r"\N".join(lines[:2])
    def stamp(sec):
        h=int(sec//3600);m=int(sec%3600//60);s=sec%60
        return f"{h}:{m:02d}:{s:05.2f}"
    ass="""[Script Info]
ScriptType: v4.00+
PlayResX: 720
PlayResY: 1280
WrapStyle: 2
ScaledBorderAndShadow: yes
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Streamer,DejaVu Sans,42,&H00FFFFFF,&H0000FFFF,&H00101515,&H00000000,-1,0,0,0,100,100,0,0,1,3,1,2,64,64,135,1
Style: Conteudo,DejaVu Sans,41,&H0059DBFF,&H0000FFFF,&H00101515,&H00000000,-1,0,0,0,100,100,0,0,1,3,1,2,64,64,135,1
Style: Fala,DejaVu Sans,42,&H00FFFFFF,&H0000FFFF,&H00101515,&H00000000,-1,0,0,0,100,100,0,0,1,3,1,2,64,64,135,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    for item in lines:
        a,b,text=item[:3]
        if b<=a:continue
        who=item[3] if len(item)>3 else "unknown"
        style={"streamer":"Streamer","content":"Conteudo"}.get(who,"Fala")
        chunks=split_words(clean(text).split())
        for i,words in enumerate(chunks):
            begin=a+(b-a)*i/len(chunks)
            end=a+(b-a)*(i+1)/len(chunks)
            if end-begin<.07:continue
            caption=wrap(" ".join(words))
            ass+=f"Dialogue: 0,{stamp(begin)},{stamp(end)},{style},,0,0,0,,{caption}\n"
    path.write_text(ass,encoding="utf-8-sig")
