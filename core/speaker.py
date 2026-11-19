"""Heuristic source-aware captions: visual webcam mouth activity, never a certainty.
Do not claim speaker identity when there is no reliable visual evidence.
"""
from __future__ import annotations
import math, statistics

def classify(src, lines, camera, start=0.0):
    """Return (start,end,text,origin); origin streamer, content or unknown."""
    if not lines:
        return []
    if not camera:
        return [(a,b,t,"unknown") for a,b,t in lines]
    try:
        import cv2
        _,cx,cy=camera
        cap=cv2.VideoCapture(str(src))
        if not cap.isOpened():
            return [(a,b,t,"unknown") for a,b,t in lines]
        # Analyze a small lower-face area rather than gameplay or HUD movement.
        end=max(float(b) for _,b,_ in lines)
        x0=max(0.0,cx-0.045); x1=min(1.0,cx+0.045)
        y0=max(0.0,cy+0.005); y1=min(1.0,cy+0.070)
        samples=[]; previous=None; t=max(0.0,float(start))
        # 2.5 FPS balances limited PC RAM and a usable movement signal.
        while t<=float(start)+end+0.3:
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
            if len(vals)<2:
                who="unknown"
            else:
                activity=statistics.median(vals)
                if activity>max(3.1,baseline+spread*0.45):
                    who="streamer"
                elif activity<baseline-spread*0.35 and len(vals)>=3:
                    who="content"
                else:
                    who="unknown"
            result.append((a,b,s,who))
        return result
    except Exception:
        return [(a,b,s,"unknown") for a,b,s in lines]

def make_ass(lines,path):
    """Captions with distinct colors; ambiguous segments receive no fake label."""
    def clean(s):
        return str(s).replace("\\","").replace("{","(").replace("}",")").replace("\n"," ")
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 720
PlayResY: 1280
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Streamer,Arial,39,&H00FFFFFF,&H0000FFFF,&H00101010,&H00000000,-1,0,0,0,100,100,0,0,1,3,1,2,32,32,110,1
Style: Conteudo,Arial,38,&H006CEBFF,&H0000FFFF,&H00101010,&H00000000,-1,0,0,0,100,100,0,0,1,3,1,2,32,32,145,1
Style: Fala,Arial,39,&H00FFFFFF,&H0000FFFF,&H00101010,&H00000000,-1,0,0,0,100,100,0,0,1,3,1,2,32,32,110,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    def timestamp(seconds):
        h=int(seconds//3600); m=int((seconds%3600)//60);s=seconds%60
        return f"{h}:{m:02d}:{s:05.2f}"
    blocks=[header]
    for item in lines:
        a,b,text=item[:3]
        who=item[3] if len(item)>3 else "unknown"
        style={"streamer":"Streamer","content":"Conteudo"}.get(who,"Fala")
        prefix={"streamer":"Streamer: ","content":"Vídeo: "}.get(who,"")
        words=(prefix+str(text)).strip().split()
        if not words:continue
        chunks=max(1,math.ceil(len(words)/6))
        for n in range(chunks):
            begin=a+(b-a)*n/chunks; end=a+(b-a)*(n+1)/chunks
            chunk=clean(" ".join(words[n*6:(n+1)*6]))
            blocks.append(f"Dialogue: 0,{timestamp(begin)},{timestamp(end)},{style},,0,0,0,,{chunk}\n")
    path.write_text("".join(blocks),encoding="utf-8-sig")
