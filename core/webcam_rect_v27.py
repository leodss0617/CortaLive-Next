"""Estimate the *entire* webcam window in a landscape livestream.
Returns its full rectangle, rather than the detected face center.
"""
from __future__ import annotations
import subprocess,statistics

W,H=320,180
def rectangle(src,side):
    command=['ffmpeg','-hide_banner','-loglevel','error','-nostdin',
             '-i',str(src),'-t','16','-vf',f'fps=1/3,scale={W}:{H},format=gray',
             '-frames:v','5','-f','rawvideo','pipe:1']
    try:
        p=subprocess.run(command,capture_output=True,timeout=42)
        if p.returncode:return None
        size=W*H
        frames=[p.stdout[i:i+size] for i in range(0,len(p.stdout),size)
                if len(p.stdout[i:i+size])==size]
        if len(frames)<2:return None
        start_y=round(H*.04);end_y=round(H*.50)
        vertical=[]
        for percent in range(19,46):
            x=round(W*percent/100) if side=='left' else round(W*(1-percent/100))
            samples=[sum(abs(f[y*W+x-2]-f[y*W+x+2]) for y in range(start_y,end_y))/(end_y-start_y)
                     for f in frames]
            vertical.append((statistics.median(samples),percent/100))
        side_start=round(W*.01) if side=='left' else round(W*.62)
        side_end=round(W*.38) if side=='left' else round(W*.99)
        horizontal=[]
        for percent in range(18,54):
            y=round(H*percent/100)
            samples=[sum(abs(f[(y-2)*W+x]-f[(y+2)*W+x])
                         for x in range(side_start,side_end))/(side_end-side_start)
                     for f in frames]
            horizontal.append((statistics.median(samples),percent/100))
        xbest=sorted(vertical,reverse=True)[:5]
        ybest=sorted(horizontal,reverse=True)[:5]
        candidates=[]
        for xscore,xnorm in xbest:
            for yscore,ynorm in ybest:
                proximity=max(0.,1.-abs(xnorm-ynorm)*1.6)
                score=min(xscore,yscore)*(.65+.35*proximity)
                candidates.append((score,xnorm,ynorm,xscore,yscore))
        _,cw,ch,vs,hs=max(candidates)
        if vs<15 or hs<13:return None
        # Keep the whole webcam window within the upper panel with extra edge margins.
        # Full-webcam safety margin: never zoom into only the face.
        cw=min(.49,max(.33,cw+.055))
        ch=min(.60,max(.36,ch+.065))
        x0=0. if side=='left' else 1.-cw
        return (round(x0,4),0.,round(cw,4),round(ch,4))
    except (OSError,subprocess.TimeoutExpired,IndexError,ValueError,ZeroDivisionError):
        return None
