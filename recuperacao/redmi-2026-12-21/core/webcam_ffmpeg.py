"""Detect top-corner streamer webcam from a video using FFmpeg only.

Works on Windows, Codespaces and Termux without OpenCV or numpy.
The strict rectangle-edge test avoids confusing a game avatar with a streamer.
"""
from __future__ import annotations
import os
import statistics
import subprocess

WIDTH=320
HEIGHT=180
SAMPLE_COUNT=5

def detect(source):
    cmd=[
        "ffmpeg","-hide_banner","-loglevel","error","-nostdin",
        "-i",str(source),"-t","18",
        "-vf",f"fps=1/4,scale={WIDTH}:{HEIGHT},format=gray",
        "-frames:v",str(SAMPLE_COUNT),"-f","rawvideo","pipe:1"
    ]
    try:
        r=subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=55,check=False)
        if r.returncode: return None
        stride=WIDTH*HEIGHT
        frames=[r.stdout[k:k+stride] for k in range(0,len(r.stdout),stride)
                if len(r.stdout[k:k+stride])==stride]
        if len(frames)<2:return None
        scores={}
        ylow=round(HEIGHT*.04);yhigh=round(HEIGHT*.38)
        for side in ("left","right"):
            x_scores=[]
            for pct in range(17,34):
                x=round(WIDTH*(pct/100 if side=="left" else 1-pct/100))
                measures=[]
                for fr in frames:
                    total=sum(abs(fr[y*WIDTH+x-2]-fr[y*WIDTH+x+2])
                              for y in range(ylow,yhigh))
                    measures.append(total/(yhigh-ylow))
                x_scores.append((statistics.median(measures),pct/100))
            h_scores=[]
            xlow,xhigh=(0,round(WIDTH*.27)) if side=="left" else (round(WIDTH*.73),WIDTH)
            for pct in range(20,42):
                y=round(HEIGHT*pct/100)
                measures=[]
                for fr in frames:
                    total=sum(abs(fr[(y-2)*WIDTH+x]-fr[(y+2)*WIDTH+x])
                              for x in range(xlow,xhigh))
                    measures.append(total/(xhigh-xlow))
                h_scores.append((statistics.median(measures),pct/100))
            scores[side]=(max(x_scores),max(h_scores))
        rank=sorted(
            ((side,min(edges[0][0],edges[1][0]),edges[0][0],edges[1][0])
             for side,edges in scores.items()),
            key=lambda x:x[1],reverse=True
        )
        side,score,v,h=rank[0]
        other=rank[1][1]
        # Both a vertical AND a horizontal boundary must be strong, persistent,
        # and distinctly stronger than the opposite corner.
        if v>=29 and h>=27 and score>1.6*max(1,other):
            return (side,.12 if side=="left" else .88,.16)
        return None
    except (OSError,subprocess.TimeoutExpired,ValueError,IndexError,ZeroDivisionError):
        return None
