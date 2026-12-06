from pathlib import Path
from datetime import datetime
root=Path.home()/'CortaLive-Next'
engine=root/'core'/'engine.py'
speaker=root/'core'/'speaker.py'
s=engine.read_text()
a=s.index('def ffmpeg_filter(')
b=s.index('\n\ndef transcribe(',a)
new="""def ffmpeg_filter(src,box=None,with_subtitles=False,with_logo=False):
    from .layout_v3 import filter_graph
    return filter_graph(src,camera=box,
                        width=int(os.environ.get('CORTALIVE_RENDER_WIDTH','720')),
                        with_logo=with_logo,with_subtitles=with_subtitles)
"""
if "from .layout_v3 import filter_graph" in s[a:b]:
    raise SystemExit("LAYOUT_ALREADY_INSTALLED")
backup=engine.with_suffix('.before-layout-v3.py')
backup.write_text(s)
engine.write_text(s[:a]+new+s[b:])
original=speaker.read_text()
start=original.index('def make_ass(')
captions=r'''def make_ass(lines,path):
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
'''
speaker.with_suffix('.before-layout-v3.py').write_text(original)
speaker.write_text(original[:start]+captions)
print('PATCHED_ENGINE_AND_SUBTITLES')
