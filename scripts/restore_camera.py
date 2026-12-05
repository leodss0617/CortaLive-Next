from pathlib import Path
import shutil
root=Path.home()/'CortaLive-Next'
p=root/'core'/'engine.py'
s=p.read_text(encoding='utf-8')
backup=p.with_name('engine.py.restored-from-windows')
if not backup.exists():shutil.copy2(p,backup)
def rep(old,new):
    global s
    n=s.count(old)
    if n!=1:raise RuntimeError('Expected 1 got %s: %s'%(n,old[:120]))
    s=s.replace(old,new,1)
rep("def face_box(src):\n    try:",
"""def face_box(src):
    try:
        from .webcam_ffmpeg import detect as detect_ffmpeg
        box=detect_ffmpeg(src)
        if box:return box
    except Exception:pass
    try:""")
start=s.index('def ffmpeg_filter(')
end=s.index('\n\ndef transcribe',start)
new='''def ffmpeg_filter(src,box=None,with_subtitles=False,with_logo=False):
    """Full reaction frame with no blurred duplication or faded logo."""
    width=int(os.environ.get('CORTALIVE_RENDER_WIDTH','720'))
    width=1080 if width>=1080 else 720
    height=width*16//9
    top_h=round(height*530/1280)
    bottom_h=height-top_h
    if box:
        side=box[0]
        webcam_w=.246; webcam_h=.260
        xpos='0' if side=='left' else f'iw*{1-webcam_w:.3f}'
        ypos='0' if side=='left' else 'ih*0.04'
        top=(f'[cam]crop=iw*{webcam_w:.3f}:ih*{webcam_h:.3f}:{xpos}:{ypos},'
             f'scale={width}:{top_h}:force_original_aspect_ratio=increase:flags=lanczos,'
             f'crop={width}:{top_h},setsar=1[top]')
        gameplay_ratio=width/bottom_h
        shift='.55' if side=='left' else '.45'
        bottom=(f'[game]crop=ih*{gameplay_ratio:.6f}:ih:'
                f'(iw-ih*{gameplay_ratio:.6f})*{shift}:0,'
                f'scale={width}:{bottom_h}:flags=lanczos,setsar=1[bottom]')
        graph=f'[0:v]split=2[cam][game];{top};{bottom};[top][bottom]vstack=inputs=2,format=yuv420p[pre]'
    else:
        ratio=width/height
        graph=(f'[0:v]crop=ih*{ratio:.6f}:ih:(iw-ih*{ratio:.6f})/2:0,'
               f'scale={width}:{height}:flags=lanczos,setsar=1,format=yuv420p[pre]')
    current='pre'
    if with_logo:
        logo_width=round(width*.205); margin=round(width*.02)
        graph+=(f';movie=logo.png,scale={logo_width}:-1,format=rgba[logo];'
                f'[{current}][logo]overlay=W-w-{margin}:{margin}:format=auto[branded]')
        current='branded'
    return graph+(f';[{current}]ass=subtitles.ass[out]' if with_subtitles
                  else f';[{current}]null[out]')
'''
s=s[:start]+new+s[end:]
s=s.replace("url,'720p,480p,best'","url,'1080p,720p,best'")
s=s.replace("'-crf','21'","'-crf','19'")
s=s.replace("'Aguardando computador'","'Aguardando motor local'")
s=s.replace("if path=='/health':return self.out(200,{'ok':True,'name':'CortaLive Next','version':'1.0'})",
            "if path=='/health':return self.out(200,{'ok':True,'name':'CortaLive Next','version':'2.5.0','renderer':'ffmpeg-webcam'})")
p.write_text(s,encoding='utf-8')
print('RESTORED_ENGINE_CAMERA_AND_LOGO_OK')
