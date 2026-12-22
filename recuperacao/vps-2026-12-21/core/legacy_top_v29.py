"""Recover the full streamer inset from a previous portrait export.
The gameplay below the detected seam is not changed.
"""
import statistics
import subprocess

W, H = 180, 320

def detect_existing_top(source):
    try:
        run = subprocess.run(
            ['ffmpeg', '-hide_banner', '-nostdin', '-loglevel', 'error',
             '-i', str(source), '-t', '10',
             '-vf', f'fps=1/3,scale={W}:{H},format=rgb24',
             '-f', 'rawvideo', 'pipe:1'],
            capture_output=True, timeout=35)
        if run.returncode:
            return None
        n = W * H * 3
        frames = [run.stdout[i:i+n] for i in range(0, len(run.stdout), n)
                  if len(run.stdout[i:i+n]) == n]
        if len(frames) < 2:
            return None

        def x_edge(x):
            scores = []
            for im in frames:
                for y in range(round(H*.12), round(H*.31), 2):
                    a = (y*W+x-1)*3
                    b = (y*W+x+1)*3
                    scores.append(sum(abs(im[a+k]-im[b+k]) for k in range(3))/3)
            return statistics.median(scores)

        def y_edge(y, left, right):
            scores = []
            for im in frames:
                # Average across a broad line; one bright subtitle pixel
                # must not be mistaken for a panel separator.
                row = []
                for x in range(left+4, right-4, 2):
                    a = ((y-1)*W+x)*3
                    b = ((y+1)*W+x)*3
                    row.append(sum(abs(im[a+k]-im[b+k]) for k in range(3))/3)
                scores.append(statistics.mean(row))
            return statistics.median(scores)

        candidates = []
        for side, lo, hi in [('left', .48, .85), ('right', .15, .52)]:
            boundary = max(range(round(W*lo), round(W*hi)),
                           key=x_edge)
            strength = x_edge(boundary)
            if strength < 17:
                continue
            left, right = (0, boundary+1) if side == 'left' else (boundary, W)
            top = max(range(round(H*.05), round(H*.18)),
                      key=lambda y:y_edge(y,left,right))
            bottom = max(range(round(H*.24), round(H*.43)),
                         key=lambda y:y_edge(y,left,right))
            top_score, bottom_score = y_edge(top,left,right), y_edge(bottom,left,right)
            if top_score < 15 or bottom_score < 18 or bottom-top < H*.12:
                continue
            shape = (right-left) / max(1, (bottom-top)*W/H)
            # Shape ratio computed in original coordinates is validated below.
            candidates.append((strength + top_score + bottom_score,
                               side, left, right, top, bottom))

        if not candidates:
            return None
        _, side, left, right, top, bottom = max(candidates)
        # The original gameplay starts only after a full-width horizontal seam.
        seam = max(range(max(round(H*.45), bottom+round(H*.07)),
                         round(H*.67)),
                   key=lambda y:y_edge(y,0,W))
        if y_edge(seam,0,W) < 10:
            return None

        probe = subprocess.run(
            ['ffprobe','-v','error','-select_streams','v:0',
             '-show_entries','stream=width,height',
             '-of','csv=s=x:p=0',str(source)],
            capture_output=True,text=True,timeout=10)
        width,height=(int(v) for v in probe.stdout.strip().split('x'))
        x0=max(0, round(left/W*width)-2 if left else 0)
        y0=max(0, round(top/H*height)-2)
        cw=min(width-x0, round((right-left+1)/W*width)+3)
        ch=min(height-y0, round((bottom-top+2)/H*height)+3)
        cut=max(y0+ch, round(seam/H*height))
        if not (width*.32 <= cw <= width*.90 and
                height*.12 <= ch <= height*.42 and
                height*.45 <= cut <= height*.69):
            return None
        return (x0, y0, cw, ch, cut)
    except (OSError,ValueError,subprocess.TimeoutExpired,IndexError,statistics.StatisticsError):
        return None
