"""Detect the actual complete webcam rectangle in a landscape livestream.
Do not include adjacent gameplay or crop the streamer's torso.
"""
from __future__ import annotations
import subprocess
import statistics

W,H=320,180

def rectangle(src,side):
    if side not in ('left','right'):
        return None
    command=['ffmpeg','-hide_banner','-loglevel','error','-nostdin',
             '-i',str(src),'-t','13','-vf',f'fps=1/3,scale={W}:{H},format=gray',
             '-frames:v','4','-f','rawvideo','pipe:1']
    try:
        p=subprocess.run(command,capture_output=True,timeout=40)
        if p.returncode:return None
        size=W*H
        frames=[p.stdout[i:i+size] for i in range(0,len(p.stdout),size)
                if len(p.stdout[i:i+size])==size]
        if len(frames)<2:return None

        def x_edge(x):
            frame_scores=[]
            for f in frames:
                samples=[abs(f[y*W+x-2]-f[y*W+x+2])
                         for y in range(round(H*.085),round(H*.41),2)]
                frame_scores.append(statistics.mean(samples))
            return statistics.median(frame_scores)

        def y_edge(y,lo,hi):
            frame_scores=[]
            for f in frames:
                samples=[abs(f[(y-2)*W+x]-f[(y+2)*W+x])
                         for x in range(lo+3,hi-3,2)]
                frame_scores.append(statistics.mean(samples))
            return statistics.median(frame_scores)

        lo,hi=((round(W*.18),round(W*.47)) if side=='left'
               else (round(W*.53),round(W*.82)))
        border=max(range(lo,hi),key=x_edge)
        strength=x_edge(border)
        if strength<12:return None

        left,right=(0,border+2) if side=='left' else (border-2,W)
        top=max(range(round(H*.025),round(H*.24)),
                key=lambda y:y_edge(y,left,right))
        bottom=max(range(round(H*.23),round(H*.57)),
                   key=lambda y:y_edge(y,left,right))
        if (y_edge(top,left,right)<12 or y_edge(bottom,left,right)<14
                or bottom-top < H*.11):
            return None
        x0=0 if side=='left' else max(0,left-2)
        x1=min(W,right+2) if side=='left' else W
        y0=max(0,top-2)
        y1=min(H,bottom+3)
        cw=(x1-x0)/W
        ch=(y1-y0)/H
        if not (.17<cw<.52 and .14<ch<.55 and y0/H<.26):
            return None
        return (round(x0/W,5),round(y0/H,5),round(cw,5),round(ch,5))
    except (OSError,subprocess.TimeoutExpired,IndexError,ValueError,
            ZeroDivisionError,statistics.StatisticsError):
        return None
