from math import isfinite

DEFAULT_FORMAT = '9:16'
DEFAULT_RESOLUTION = 720
FILE_SIZES = {
    '9:16': {720:(720,1280),1080:(1080,1920)},
    '16:9': {720:(1280,720),1080:(1920,1080)},
    '1:1': {720:(720,720),1080:(1080,1080)},
}
PREVIEW_SIZES = {'9:16':(288,512),'16:9':(512,288),'1:1':(512,512)}
GEOMETRY = ('x','y','size')

def canvas_fields(output_format, resolution):
    if not isinstance(output_format,str) or output_format not in FILE_SIZES:
        raise ValueError('Formato inválido. Escolha 9:16, 16:9 ou 1:1.')
    if type(resolution) is not int or resolution not in FILE_SIZES[output_format]:
        raise ValueError('Resolução inválida. Escolha 720p ou 1080p.')
    return {'format':output_format,'resolution':resolution}

def output_size(p,preview=False):
    settings=canvas_fields(p.get('format',DEFAULT_FORMAT),p.get('resolution',DEFAULT_RESOLUTION))
    f=settings['format']
    return PREVIEW_SIZES[f] if preview else FILE_SIZES[f][settings['resolution']]

def position_fields(row):
    if not any(key in row for key in GEOMETRY):
        return {}
    values=[row.get(key) for key in GEOMETRY]
    if not all(type(v) in (int,float) and -1<=v<=1 and isfinite(v) for v in values):
        raise ValueError('Posição ou tamanho da sobreposição inválido.')
    x,y,size=values
    if not .1<=size<=1 or x<0 or y<0 or x+size>1.000000001 or y+size>1.000000001:
        raise ValueError('Mantenha a sobreposição dentro da tela.')
    return dict(zip(GEOMETRY,values))

def layer_box(row,w,h):
    coords=position_fields(row)
    if not coords:return 0,0,w,h
    x,y,size=(coords[k] for k in GEOMETRY)
    even=lambda t:round(t/2)*2
    bw,bh=max(2,even(w*size)),max(2,even(h*size))
    return min(w-bw,even(w*x)),min(h-bh,even(h*y)),bw,bh

# A frame is a scene-level adjustment; source offsets, overlays and audio are unchanged.
SCENE_FOCUS = {'center':(.5,.5),'left':(0,.5),'right':(1,.5),'top':(.5,0),'bottom':(.5,1),'close':(.5,.5)}

def scene_frame_fields(row):
    if 'frameCrop' in row:
        custom=row['frameCrop']
        if not isinstance(custom,dict) or set(custom)!={'x','y','zoom'}:
            raise ValueError('Enquadramento manual inválido')
        x,y,z=(custom[k] for k in ('x','y','zoom'))
        if not all(type(v) in (int,float) and isfinite(v) for v in (x,y,z)) or not (0<=x<=1 and 0<=y<=1 and 0.25<=z<=3):
            raise ValueError('Zoom de 0,25× a 3×, posição entre 0% e 100%')
        return {'frameCrop':{'x':round(x,3),'y':round(y,3),'zoom':round(z,3)}}
    frame=row.get('frame','fit')
    if frame=='fit':return {}
    if not isinstance(frame,str) or frame not in SCENE_FOCUS:
        raise ValueError('Enquadramento da cena inválido')
    return {'frame':frame}

def cover_filter(row,w,h):
    frame=row.get('frame')
    zoom=1
    if 'frameCrop' in row:
        values=scene_frame_fields(row)['frameCrop']
        x,y,zoom=(values[k] for k in ('x','y','zoom'))
    elif frame in SCENE_FOCUS:
        x,y=SCENE_FOCUS[frame]
        zoom=1.16 if frame=='close' else 1
    else:
        return ''
    # Match object-fit cover on a zoomed area, biased to the same X/Y position.
    sw,sh=max(2,int(w*zoom)//2*2),max(2,int(h*zoom)//2*2)
    prefix=f'fps=24,scale={sw}:{sh}:force_original_aspect_ratio=increase:force_divisible_by=2,'
    if zoom>=1:
        return prefix+f'crop={w}:{h}:(iw-ow)*{x}:(ih-oh)*{y},setsar=1,format=yuv420p'
    # Crop only the overflowing axes; position the remaining image in the canvas.
    # Same normalized alignment is used for positive (padding) and negative (crop) offsets.
    return (prefix+f"crop='min(iw,{w})':'min(ih,{h})':(iw-ow)*{x}:(ih-oh)*{y},"
            f'pad={w}:{h}:(ow-iw)*{x}:(oh-ih)*{y}:color=black,setsar=1,format=yuv420p')
