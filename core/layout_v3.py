"""Compose a vertical clip with the complete webcam and original content."""
from __future__ import annotations
import json, math, re, subprocess, statistics
from pathlib import Path
from .camera_single import (crop_geometry, crop_x_expression, detect_content_bounds)

BRAND_STRIP = Path(__file__).resolve().parent.parent / "assets" / "brand_strip.png"
# Native aspect ratio of brand_strip.png.
BRAND_WIDTH, BRAND_HEIGHT = 1080, 272


def hysteresis_layout_schedule(observations, duration, confirmations=2,
                               min_confidence=.55):
    """Turn sampled single/reaction detections into stable contiguous intervals."""
    duration=max(0.0,float(duration))
    if duration<=0:
        return []
    rows=[]
    for item in observations:
        start=max(0.0,min(duration,float(item.get('start',0))))
        end=max(start,min(duration,float(item.get('end',start))))
        mode=item.get('mode')
        confidence=float(item.get('confidence',0))
        if end>start and mode in ('single','reaction'):
            rows.append(dict(start=start,end=end,mode=mode,confidence=confidence,
                             camera=item.get('camera'),focus_tracks=item.get('focus_tracks') or [],
                             face_track=item.get('face_track') or []))
    rows.sort(key=lambda item:item['start'])
    initial=(rows[0] if rows and rows[0]['start']==0 and
             rows[0]['confidence']>=min_confidence else
             {'start':0,'mode':'single','camera':None,'focus_tracks':[],'face_track':[]})
    active=initial['mode']
    camera=initial.get('camera') if active=='reaction' else None
    tracks=[]
    face_track=[]
    transitions=[(0.0,active,camera,tracks,face_track)]
    pending=None
    streak=0
    for item in rows:
        if item['confidence']<min_confidence or item['mode']==active:
            pending=None
            streak=0
            if item['mode']==active:
                if active=='reaction' and item.get('camera'):
                    camera=item['camera']
                    transitions[-1]=(transitions[-1][0],active,camera,tracks,face_track)
                if active=='single':
                    tracks.extend(item.get('focus_tracks') or [])
                    face_track.extend(item.get('face_track') or [])
            continue
        if pending==item['mode']:
            streak+=1
        else:
            pending=item['mode']
            streak=1
        if streak>=max(1,int(confirmations)):
            active=item['mode']
            camera=item.get('camera') if active=='reaction' else None
            tracks=list(item.get('focus_tracks') or [])
            face_track=list(item.get('face_track') or [])
            at=item['start']
            if at>transitions[-1][0]:
                transitions.append((at,active,camera,tracks,face_track))
            pending=None
            streak=0
    schedule=[]
    for index,(start,mode,camera,focus_tracks,face_track) in enumerate(transitions):
        end=transitions[index+1][0] if index+1<len(transitions) else duration
        if end<=start:
            continue
        segment={'start':start,'end':end,'mode':mode,'camera':camera,
                 'focus_tracks':focus_tracks,'face_track':face_track}
        if schedule and schedule[-1]['mode']==mode and schedule[-1]['camera']==camera:
            schedule[-1]['end']=end
            schedule[-1]['focus_tracks']=focus_tracks or schedule[-1]['focus_tracks']
        else:
            schedule.append(segment)
    if not schedule:
        return [{'start':0.0,'end':duration,'mode':'single','camera':None,'focus_tracks':[],'face_track':[]}]
    schedule[0]['start']=0.0
    schedule[-1]['end']=duration
    return schedule


def fit_center_title(title, max_width=474, max_font=36, min_font=18):
    """Wrap and size a two-line ASS title for the 540px-wide center band."""
    words=' '.join(str(title or '').split()).split()
    if not words:
        return '',max_font
    if len(' '.join(words))<=int(max_width/(max_font*.56)):
        lines=[' '.join(words)]
    else:
        best=None
        for split in range(1,len(words)):
            left=' '.join(words[:split]);right=' '.join(words[split:])
            longest=max(len(left),len(right))
            if longest*min_font*.56<=max_width:
                balance=abs(len(left)-len(right))
                if best is None or balance<best[0]:
                    best=(balance,left,right)
        if best:
            lines=[best[1],best[2]]
        else:
            lines=[' '.join(words)]
    longest=max(map(len,lines))
    size=max(min_font,min(max_font,int(max_width/(max(1,longest)*.56))))
    return r'\N'.join(lines),size

def video_size(source):
    p=subprocess.run(['ffprobe','-v','error','-select_streams','v:0',
        '-show_entries','stream=width,height','-of','json',str(source)],
        capture_output=True,text=True,timeout=15,check=True)
    stream=json.loads(p.stdout).get('streams') or []
    if not stream:raise ValueError('Vídeo não possui faixa de imagem')
    return int(stream[0]['width']),int(stream[0]['height'])

def stacked_bands(source):
    """Locate an already-edited vertical video with a central streamer window."""
    w,h=video_size(source)
    if h<=w*1.32:return None
    rw,rh=180,320
    p=subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-nostdin',
      '-i',str(source),'-t','14','-vf',f'fps=1/3,scale={rw}:{rh},format=gray',
      '-frames:v','5','-f','rawvideo','pipe:1'],capture_output=True,timeout=35)
    if p.returncode:return None
    n=rw*rh
    frames=[p.stdout[i:i+n] for i in range(0,len(p.stdout),n)
            if len(p.stdout[i:i+n])==n]
    if len(frames)<3:return None
    scores={}
    for y in range(1,rh):
        values=[]
        for f in frames:
            before=(y-1)*rw;after=y*rw
            values.append(sum(abs(f[after+x]-f[before+x]) for x in range(9,rw-9))/(rw-18))
        scores[y]=statistics.median(values)
    def peak(lo,hi):
        return max(range(round(lo*rh),round(hi*rh)),key=lambda y:scores[y])
    a=peak(.105,.32);b=peak(.33,.60)
    if scores[a]<36 or scores[b]<23 or not .12<(b-a)/rh<.38:return None
    return round(a/rh,5),round(b/rh,5)

def _panel(src,name,w,h):
    """Fill one composition panel edge-to-edge, without blurred side bands."""
    return (f'[{src}]scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,'
            f'crop={w}:{h},setsar=1,format=yuv420p[{name}]')


def select_crop_position(scores,crop_width,frame_width,webcam=None,min_gain=.15):
    """Pick a stable crop center, moving only for a meaningful saliency gain."""
    if not scores or crop_width>=frame_width:
        return 0
    crop_width=max(1,min(int(crop_width),int(frame_width)))
    center=(frame_width-crop_width)//2
    prefix=[0]
    raw_prefix=[0]
    edge=max(1,round(frame_width*.08))
    for index,value in enumerate(scores):
        raw=max(0,float(value))
        weight=12.0 if index<edge or index>=frame_width-edge else 1.0
        prefix.append(prefix[-1]+raw*weight)
        raw_prefix.append(raw_prefix[-1]+raw)
    def score(x):
        return prefix[x+crop_width]-prefix[x]
    def raw_score(x):
        return raw_prefix[x+crop_width]-raw_prefix[x]
    max_x=frame_width-crop_width
    candidates=range(0,max_x+1,2)
    best=max(candidates,key=score)
    centered_score=score(center)
    best_raw=raw_score(best)
    edge_width=max(1,round(frame_width*.25))
    left_edge=raw_prefix[edge_width]
    right_edge=raw_prefix[-1]-raw_prefix[frame_width-edge_width]
    anchors=[]
    if left_edge>=best_raw*.20:
        anchors.append((left_edge,0))
    if right_edge>=best_raw*.20:
        anchors.append((right_edge,max_x))

    webcam_override=False
    if webcam and len(webcam)>=4:
        wx,_,ww,_=map(float,webcam[:4])
        if wx+ww/2>=.5 and left_edge>=best_raw*.20:
            best=0
            webcam_override=True
        elif wx+ww/2<.5 and right_edge>=best_raw*.20:
            best=max_x
            webcam_override=True
        left=max(0,round(wx*frame_width))
        right=min(frame_width,round((wx+ww)*frame_width))
        clear=[x for x in candidates if x+crop_width<=left or x>=right]
        if clear:
            clear_best=max(clear,key=score)
            if not webcam_override and score(clear_best)>=score(best)*.90:
                best=clear_best
                webcam_override=True

    if not webcam_override and anchors:
        best=max(anchors,key=lambda item:item[0])[1]

    if centered_score==0:
        return center
    gain=(score(best)-centered_score)/centered_score
    if best==center or (gain<min_gain and not webcam_override):
        return center
    return int(best)


def should_apply_band_position(current,band,center):
    """Do not let right-heavy thumbnails displace an anchored left menu rail."""
    return not (int(current)==0 and int(band)>int(center)+20)


def select_crop_position_from_band(scores,crop_width,frame_width,min_gain=.08):
    """Center a lower-screen text band only when it retains more visible detail."""
    if not scores or crop_width>=frame_width:
        return 0
    crop_width=max(1,min(int(crop_width),int(frame_width)))
    center=(frame_width-crop_width)//2
    prefix=[0]
    for value in scores:
        prefix.append(prefix[-1]+max(0,float(value)))
    max_x=frame_width-crop_width
    positions=range(0,max_x+1,2)
    score=lambda x:prefix[x+crop_width]-prefix[x]
    best=max(positions,key=score)
    baseline=score(center)
    if baseline<=0 or score(best)<baseline*(1+min_gain):
        return center
    return int(best)


def smooth_crop_positions(positions,max_step):
    """Reject one-sample saliency spikes and bound movement between samples."""
    raw=[int(value) for value in positions]
    if not raw:
        return []
    filtered=[]
    for i in range(len(raw)):
        window=sorted((raw[max(0,i-1)],raw[i],raw[min(len(raw)-1,i+1)]))
        filtered.append(window[1])
    result=[]
    step=max(0,int(max_step))
    for value in filtered:
        if result and step:
            value=max(result[-1]-step,min(result[-1]+step,value))
        elif result:
            value=result[-1]
        result.append(value)
    return result


def crop_position_expression(points):
    """Build a piecewise-linear FFmpeg expression from (seconds, x) points."""
    points=list(points)
    if not points:
        return '0'
    expression=str(int(points[-1][1]))
    for (t0,x0),(t1,x1) in reversed(list(zip(points,points[1:]))):
        span=max(.001,float(t1)-float(t0))
        expr=f'{int(x0)}+({int(x1)-int(x0)})*(t-{float(t0):.3f})/{span:.3f}'
        expression=f'if(lt(t,{float(t1):.3f}),{expr},{expression})'
    return expression


def _adaptive_crop_positions(source,camera,source_w,source_h,crop_width,start=0):
    """Sample gameplay detail/motion, excluding webcam pixels from saliency."""
    rw,rh=320,180
    try:
        proc=subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-nostdin',
            '-ss',str(max(0,float(start))),'-i',str(source),'-vf',f'fps=1/2,scale={rw}:{rh},format=gray',
            '-frames:v','90','-f','rawvideo','pipe:1'],capture_output=True,timeout=50)
        if proc.returncode:
            return [(0,(source_w-crop_width)//2)]
        size=rw*rh
        frames=[proc.stdout[i:i+size] for i in range(0,len(proc.stdout),size)
                if len(proc.stdout[i:i+size])==size]
        if not frames:
            return [(0,(source_w-crop_width)//2)]

        cam=None
        if camera and len(camera)>=7:
            cam=tuple(map(float,camera[3:7]))
        low_crop=max(2,min(rw,round(crop_width/source_w*rw)))
        previous=None
        points=[]
        for index,frame in enumerate(frames):
            profile=[0.0]*rw
            lower_profile=[0.0]*rw
            for y in range(rh):
                row=y*rw
                masked=bool(cam and cam[1]<=y/rh<cam[1]+cam[3])
                if masked:
                    continue
                for x in range(rw):
                    pos=row+x
                    value=frame[pos]
                    if x:
                        horizontal=abs(value-frame[pos-1])
                        profile[x]+=horizontal
                        if y>=round(rh*.70):lower_profile[x]+=horizontal
                    if y:
                        vertical=abs(value-frame[pos-rw])*.65
                        profile[x]+=vertical
                        if y>=round(rh*.70):lower_profile[x]+=vertical
                    if previous is not None:
                        profile[x]+=abs(value-previous[pos])*.45
            low_x=select_crop_position(profile,low_crop,rw,cam)
            band_x=select_crop_position_from_band(lower_profile,low_crop,rw)
            if (sum(lower_profile)>100000 and abs(band_x-low_x)>=4 and
                    should_apply_band_position(low_x,band_x,(rw-low_crop)//2)):
                low_x=band_x
            source_x=round(low_x/rw*(source_w-crop_width)/2)*2
            points.append((index*2,source_x))
            previous=frame
        max_step=max(24,round((source_w-crop_width)*.10))
        positions=smooth_crop_positions([x for _,x in points],max_step)
        return [(points[i][0],positions[i]) for i in range(len(points))]
    except (OSError,subprocess.TimeoutExpired,ValueError):
        return [(0,(source_w-crop_width)//2)]


def _adaptive_game_panel(src,name,source,source_w,source_h,w,h,camera):
    crop_width=min(source_w,2*round((source_h*w/h)/2))
    points=_adaptive_crop_positions(source,camera,source_w,source_h,crop_width)
    x_expr=crop_position_expression(points)
    return (f'[{src}]crop={crop_width}:{source_h}:\'{x_expr}\':0,'
            f'scale={w}:{h}:flags=lanczos,setsar=1,format=yuv420p[{name}]')


def detect_primary_faces(source,start=0,duration=30):
    """Return lightweight Haar face tracks; absent OpenCV means no confident face."""
    try:
        import cv2
    except ImportError:
        return []
    cap=cv2.VideoCapture(str(source))
    if not cap.isOpened():
        return []
    from .camera_single import resolve_haar_cascade
    cascade_path=resolve_haar_cascade(cv2)
    if not cascade_path:
        cap.release()
        return []
    cascade=cv2.CascadeClassifier(cascade_path)
    if cascade.empty():
        cap.release()
        return []
    count=max(1,min(8,int(duration//4)+1))
    times=[min(max(0,start+i*max(2,duration/max(1,count-1))),start+duration-1)
           for i in range(count)]
    tracks=[]
    previous=None
    for sec in times:
        cap.set(cv2.CAP_PROP_POS_MSEC,sec*1000)
        ok,frame=cap.read()
        if not ok:
            continue
        h,w=frame.shape[:2]
        ratio=min(1.0,960/w)
        if ratio<1:
            frame=cv2.resize(frame,(960,max(1,round(h*ratio))),interpolation=cv2.INTER_AREA)
        fh,fw=frame.shape[:2]
        gray=cv2.equalizeHist(cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY))
        faces=cascade.detectMultiScale(gray,scaleFactor=1.1,minNeighbors=5,
            minSize=(max(24,round(fw*.025)),max(24,round(fh*.025))))
        if not len(faces):
            continue
        largest=max(bw*bh for _,_,bw,bh in faces)
        plausible=[f for f in faces if f[2]*f[3]>=largest*.62]
        if previous is None:
            x,y,bw,bh=max(plausible,key=lambda f:f[2]*f[3])
        else:
            x,y,bw,bh=min(plausible,key=lambda f:
                abs((f[0]+f[2]/2)/fw-previous[1]) +
                .5*abs((f[1]+f[3]/2)/fh-previous[2]))
        track=(float(sec-start),(x+bw/2)/fw,(y+bh/2)/fh,bw/fw,bh/fh)
        tracks.append(track)
        previous=track
    cap.release()
    if len(tracks)<2:
        return []
    stable=[t for t in tracks if sum(abs(t[1]-o[1])<.22 and abs(t[2]-o[2])<.20
                                     for o in tracks)>=2]
    return stable if len(stable)>=2 else []


def _camera_consensus(boxes):
    groups=[]
    for box in boxes:
        # Reject stable UI/scene rectangles that are too tall to be a typical
        # landscape streamer inset; webcam_rect can otherwise mistake them for
        # an overlay throughout a single-camera shot. 4:3 webcams still pass.
        bw,bh=box[5],box[6]
        aspect=(bw*16)/(bh*9) if bh else 0
        area=bw*bh
        if aspect<1.28 or aspect>2.6 or area>.18:
            continue
        side=box[0]
        peers=[b for b in boxes if b[0]==side and
               max(abs(a-bb) for a,bb in zip(box[3:7],b[3:7]))<=.055]
        if len(peers)>=2:
            groups.append(peers)
    if not groups:
        return None
    group=max(groups,key=len)
    side=group[0][0]
    left=max(b[3] for b in group);top=max(b[4] for b in group)
    right=min(b[3]+b[5] for b in group);bottom=min(b[4]+b[6] for b in group)
    if right<=left or bottom<=top:
        return None
    return (side,(left+right)/2,(top+bottom)/2,left,top,right-left,bottom-top)


def classify_layout(source,requested='auto',camera=None,start=0,duration=30):
    """Choose reaction only when a stable inset also contains a real face."""
    if requested=='single':
        return 'single',None,1.0,detect_primary_faces(source,start,duration)
    if requested not in ('auto','reaction'):
        requested='auto'
    from .camera_single import camera_face_confidence
    if requested=='auto' and camera:
        presence=camera_face_confidence(source,camera,start,duration,samples=7)
        if presence>=4/7:
            return 'reaction',camera,presence,[]
        tracks=detect_primary_faces(source,start,duration)
        confidence=min(1.0,len(tracks)/3) if tracks else 2/3
        return 'single',None,confidence,tracks
    from .webcam_rect_v27 import detect
    window=min(10,max(4,duration/3))
    starts=(start,start+max(0,(duration-window)/2),start+max(0,duration-window))
    boxes=[]
    for offset in starts:
        found=detect(source,start=offset,duration=window)
        if found:
            boxes.append(found)
    consensus=_camera_consensus(boxes)
    if consensus:
        presence=camera_face_confidence(source,consensus,start,duration,samples=7)
        if presence>=4/7:
            return 'reaction',consensus,min(len(boxes)/3,presence),[]
    tracks=detect_primary_faces(source,start,duration)
    confidence=min(1.0,len(tracks)/3) if tracks else 2/3
    return 'single',None,confidence,tracks


def _single_camera_panel(src,name,source,source_w,source_h,w,h,face_tracks,start=0):
    crop_width=min(source_w,2*round((source_h*w/h)/2))
    if face_tracks:
        points=[]
        for t,cx,cy,bw,bh in face_tracks:
            x=max(0,min(source_w-crop_width,round((cx*source_w-crop_width/2)/2)*2))
            points.append((float(t),x))
        points=smooth_crop_positions([x for _,x in points],max(24,round((source_w-crop_width)*.10)))
        points=[(face_tracks[i][0],points[i]) for i in range(len(points))]
        x_expr=crop_position_expression(points)
        crop=f"crop={crop_width}:{source_h}:'{x_expr}':0"
    else:
        center=(source_w-crop_width)//2
        points=_adaptive_crop_positions(source,None,source_w,source_h,crop_width,start=start)
        # Without a confident face track, allow only a modest saliency pan from
        # the safe center. High-contrast UI or room lights must not pull a face
        # completely out of frame.
        max_offset=round((source_w-crop_width)*.08/2)*2
        lower=max(0,center-max_offset);upper=min(source_w-crop_width,center+max_offset)
        positions=[max(lower,min(upper,x)) for _,x in points]
        positions=smooth_crop_positions(positions,max(24,round((source_w-crop_width)*.04)))
        points=[(points[i][0],positions[i]) for i in range(len(points))]
        x_expr=crop_position_expression(points)
        crop=f"crop={crop_width}:{source_h}:'{x_expr}':0"
    return (f'[{src}]fps=24,{crop},scale={w}:{h}:flags=lanczos,setsar=1,'
            f'format=yuv420p[{name}]')


def _camera_crop(camera,w,h):
    if len(camera)>=7:
        x,y,cw,ch=map(float,camera[3:7])
    else:
        cw,ch=.34,.39
        x,y=(0 if camera[0]=='left' else 1-cw),0

    # Round inward for chroma alignment. Expanding rounded edges would
    # introduce pixels outside the measured webcam window.
    left=2*math.ceil(max(0,x)*w/2-1e-8)
    top=2*math.ceil(max(0,y)*h/2-1e-8)
    right=2*math.floor(min(1,x+cw)*w/2+1e-8)
    bottom=2*math.floor(min(1,y+ch)*h/2+1e-8)
    if right-left<2 or bottom-top<2:
        raise ValueError('Moldura de webcam inválida')
    return f'crop={right-left}:{bottom-top}:{left}:{top}'


def _reaction_content_panel(src,name,w,h):
    """Fit the untouched 16:9 source in the panel and fill only its inner margins."""
    return (f'[{src}]scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos,'
            f'pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=0x101820,setsar=1,'
            f'format=yuv420p[{name}]')


def filter_graph(source,camera=None,width=720,with_logo=False,with_subtitles=False,
                 layout_mode='auto',focus_tracks=None,duration=30,start=0,face_track=None,
                 layout_segments=None,input_label='0:v',output_label='pre'):
    if layout_segments:
        segments=list(layout_segments)
        if any(item.get('mode')=='reaction' for item in segments):
            width=720
        branches=[]
        for index,segment in enumerate(segments):
            source_label=f'temporal_source_{index}'
            branch_label=f'temporal_layout_{index}'
            branches.append((source_label,branch_label,segment))
        parts=[f'[{input_label}]split={len(branches)}'+''.join(f'[{source_label}]' for source_label,_,_ in branches)]
        for source_label,branch_label,segment in branches:
            begin=max(0.0,float(segment['start']))
            finish=max(begin,float(segment['end']))
            parts.append(f'[{source_label}]trim=start={begin:.3f}:end={finish:.3f},setpts=PTS-STARTPTS[{source_label}_trim]')
            branch=filter_graph(source,camera=segment.get('camera'),width=width,
                with_logo=with_logo,with_subtitles=False,layout_mode=segment['mode'],
                focus_tracks=[(max(0,float(item[0])-begin),*item[1:])
                    for item in (segment.get('focus_tracks') or [])],duration=finish-begin,start=0,
                face_track=([(max(0,float(t)-begin),x)
                    for t,x in segment.get('face_track',[])] or None),
                input_label=f'{source_label}_trim',output_label=branch_label)
            labels={'pre','base','camraw','game','cam','top','bottom','brandstrip',
                    'logo','branded','socialized','socialicons'}
            branch=re.sub(r'\[([a-z]+)\]',lambda match:
                f'[{branch_label}_{match.group(1)}]' if match.group(1) in labels
                else match.group(0),branch)
            parts.append(branch)
        concat_inputs=''.join(f'[{branch_label}]' for _,branch_label,_ in branches)
        parts.append(f'{concat_inputs}concat=n={len(branches)}:v=1:a=0[{output_label}]')
        graph=';'.join(parts)
        if with_subtitles:
            return graph+f';[{output_label}]ass=subtitles.ass[out]'
        return graph+f';[{output_label}]null[out]'
    w,h=video_size(source)
    width=1080 if int(width)>=1080 else 720 if int(width)>=720 else 540
    height=width*16//9
    if face_track is not None:
        layout_mode='single'
        focus_tracks=[]
    elif layout_mode=='auto':
        layout_mode,camera,_,focus_tracks=classify_layout(
            source,requested='auto',camera=camera,start=start,duration=duration)
    elif layout_mode=='reaction' and camera is None:
        layout_mode,camera,_,focus_tracks=classify_layout(
            source,requested='reaction',start=start,duration=duration)
    elif layout_mode=='single' and focus_tracks is None and face_track is None:
        focus_tracks=detect_primary_faces(source,duration=duration)

    reaction=layout_mode=='reaction' and bool(camera)
    brand_strip = reaction and with_logo and BRAND_STRIP.is_file()
    if face_track and h<=w*1.32:
        content=detect_content_bounds(source) or (0,h)
        content_top,content_bottom=content
        content_h=max(2,content_bottom-content_top)
        crop_w,crop_h=crop_geometry(w,content_h)
        crop_y=content_top+(content_h-crop_h)//2
        x=crop_x_expression(face_track)
        graph=(f'[{input_label}]fps=24,crop={crop_w}:{crop_h}:{x}:{crop_y},'
               f'scale={width}:{height}:flags=lanczos,setsar=1,format=yuv420p[pre]')
    elif h>w*1.32 and layout_mode!='single':
        # Keep the established repair path for already-composed portrait input.
        from .legacy_top_v29 import detect_existing_top
        legacy=detect_existing_top(source)
        if legacy:
            x,y,cw,ch,cut=legacy
            top_h=max(2,round((cut/h*height)/2)*2)
            graph=(f'[{input_label}]fps=24,split=2[keep][camraw];'
                   f'[keep]scale={width}:{height}:flags=lanczos,setsar=1[base];'
                   f'[camraw]crop={cw}:{ch}:{x}:{y}[cam];'
                   f'{_panel("cam","top",width,top_h)};'
                   f'[base][top]overlay=0:0:format=auto,format=yuv420p[pre]')
        else:
            graph=(f'[{input_label}]fps=24,scale={width}:{height}:flags=lanczos,'
                   f'setsar=1,format=yuv420p[pre]')
    elif reaction:
        width,height=720,1280
        upper,band,lower=486,154,640
        graph=(f'[{input_label}]fps=24,split=2[camraw][game];'
               f'[camraw]{_camera_crop(camera,w,h)}[cam];'
               f'[cam]scale={width}:{upper}:force_original_aspect_ratio=increase:flags=lanczos,'
               f'crop={width}:{upper}:(iw-ow)/2:(ih-oh)/2,setsar=1,format=yuv420p[top];'
               f'[game]format=yuv444p,scale={width}:{lower}:'
               f'force_original_aspect_ratio=decrease:flags=lanczos,setsar=1,'
               f'pad={width}:{lower}:(ow-iw)/2:(oh-ih)/2:color=0x101010,'
               f'format=yuv420p[bottom];')
        if brand_strip:
            graph+=(f'movie=brand_strip.png,scale=-2:{band}:flags=lanczos,setsar=1,'
                    f'format=yuv444p,pad={width}:{band}:(ow-iw)/2:0:color=0x1e4862,'
                    f'format=yuv420p[brandstrip];')
        else:
            graph+=(f'color=c=0x101010:s={width}x{band}:r=24,format=yuv420p[brandstrip];')
        graph+='[top][brandstrip][bottom]vstack=inputs=3[pre]'
    elif h>w*1.32 and layout_mode=='single':
        graph=(f'[{input_label}]fps=24,scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,'
               f'crop={width}:{height},setsar=1,format=yuv420p[pre]')
    else:
        graph=_single_camera_panel(input_label,'pre',source,w,h,width,height,focus_tracks,start=start)

    label='pre'
    if with_logo and not reaction:
        if face_track:
            logo_width=round(width*.23)
            margin=round(width*.04)
            position=f'W-w-{margin}:{margin}'
        else:
            logo_width=round(width*.14)
            margin=round(width*.03)
            position=f'W-w-{margin}:{margin}'
        graph+=(f';movie=logo.png,format=rgba,scale={logo_width}:-2[logo];'
                f'[{label}][logo]overlay={position}:format=auto[branded]')
        label='branded'
    # CORTALIVE_CAMERA_BRANDING_V1
    if with_logo and BRAND_STRIP.is_file() and (layout_mode == 'single' or bool(face_track)) and not reaction:
        icons_width=max(2,2*round(width*.34/2))
        margin=round(width*.04)
        graph+=(f';movie=platform_icons.png,'
                f'scale={icons_width}:-2:flags=lanczos,format=rgba[socialicons];'
                f'[{label}][socialicons]overlay={margin}:H-h-{margin}:'
                f'format=auto[socialized]')
        label="socialized"

    if input_label!='0:v':
        return graph+f';[{label}]null[{output_label}]'
    return graph+(f';[{label}]ass=subtitles.ass[out]' if with_subtitles
                  else f';[{label}]null[out]')
