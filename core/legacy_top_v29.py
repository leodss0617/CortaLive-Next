"""Recognize legacy portrait clips with the streamer inset above an empty navy stripe."""
import statistics
import subprocess

W,H=180,320

def detect_existing_top(source):
    try:
        cmd=['ffmpeg','-hide_banner','-nostdin','-loglevel','error',
             '-i',str(source),'-t','9','-vf',f'fps=1/3,scale={W}:{H},format=rgb24',
             '-f','rawvideo','pipe:1']
        run=subprocess.run(cmd,capture_output=True,timeout=28)
        if run.returncode:return None
        n=W*H*3
        frames=[run.stdout[i:i+n] for i in range(0,len(run.stdout),n)
                if len(run.stdout[i:i+n])==n]
        if not frames:return None
        def avg_row(y):
            output=[]
            for im in frames:
                row=im[y*W*3:(y+1)*W*3]
                samples=[(row[i],row[i+1],row[i+2]) for i in range(0,len(row),9)]
                mean=[sum(p[ch] for p in samples)/len(samples) for ch in range(3)]
                stdev=(sum((v[ch]-mean[ch])**2 for v in samples for ch in range(3))/(len(samples)*3))**.5
                output.append((mean,stdev))
            return output
        mid=avg_row(round(H*.47))
        if any(dev>4 or not (0<=m[0]<=35 and 10<=m[1]<=60 and 20<=m[2]<=85)
               for m,dev in mid):return None
        end=None
        for y in range(int(H*.40),int(H*.63)):
            status=avg_row(y)
            if any(dev>9 or sum(abs(m[ch]-mid[k][0][ch]) for ch in range(3))>32
                   for k,(m,dev) in enumerate(status)):
                end=y;break
        if end is None or not (H*.46<=end<=H*.63):return None
        def edge_x(x):
            vals=[]
            for im in frames:
                for y in range(round(H*.12),round(H*.32),2):
                    a=(y*W+x-1)*3;b=(y*W+x+1)*3
                    vals.append(sum(abs(im[a+k]-im[b+k]) for k in range(3))/3)
            return statistics.mean(vals)
        right=max(range(round(W*.5),round(W*.86)),key=edge_x)
        if edge_x(right)<19:return None
        def edge_y(y):
            vals=[]
            for im in frames:
                for x in range(5,right-2,2):
                    a=((y-1)*W+x)*3;b=((y+1)*W+x)*3
                    vals.append(sum(abs(im[a+k]-im[b+k]) for k in range(3))/3)
            return statistics.mean(vals)
        top=max(range(round(H*.05),round(H*.18)),key=edge_y)
        bottom=max(range(round(H*.24),round(H*.43)),key=edge_y)
        if edge_y(top)<20 or edge_y(bottom)<25 or bottom-top<round(H*.12):return None
        probe=subprocess.run(['ffprobe','-v','error','-select_streams','v:0',
          '-show_entries','stream=width,height','-of','csv=s=x:p=0',str(source)],
          capture_output=True,text=True,timeout=8)
        width,height=(int(v) for v in probe.stdout.strip().split('x'))
        y0=max(0,round(top/H*height)-2)
        cw=min(width,round((right+1)/W*width)+2)
        ch=min(height-y0,round((bottom-top+2)/H*height)+3)
        panel=min(height,round(end/H*height))
        if cw<width*.48 or panel<ch or panel>height*.65:return None
        return 0,y0,cw,ch,panel
    except (OSError,ValueError,subprocess.TimeoutExpired,IndexError):
        return None
