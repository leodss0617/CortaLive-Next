"""Explicit alternate edits; never change an automatic capture or its source clip."""
import json
import math
import re
from pathlib import Path

EXTENSIONS = {'extend_10': 10, 'extend_20': 20, 'extend_30': 30}
MISSING_TAIL = 'A gravação disponível não tem áudio ou vídeo suficiente depois do final para esse ajuste.'
MARGIN = .22

class EditSourceUnavailable(ValueError):
    pass

def _seconds(value):
    if type(value) in (int, float) and math.isfinite(value) and .1 <= value <= 180:
        return float(value)
    return None

def _known_available(manifest):
    value=manifest.get('available')
    if type(value) in (int,float) and math.isfinite(value) and 0<value<=1800:
        return float(value)
    return None

def _window_sources(manifest, originals, session):
    """Return a verified original window and only adjacent, finalized segments."""
    clip_end = float(manifest['offset']) + float(manifest['duration'])
    original = list(originals)
    available = _known_available(manifest)
    # The recorded ffprobe duration is conservative for the exact original set.
    fallback = (original, available) if available is not None else (original, clip_end)
    timeline = Path(session) / 'capture-timeline.json'
    try:
        if timeline.is_symlink() or timeline.stat().st_size > 4 * 1024 * 1024:
            return fallback
        rows = json.loads(timeline.read_text(encoding='utf-8'))
        if not isinstance(rows,list) or len(rows)>20000:return fallback
        keys = [str(f.resolve(strict=True)) for f in original]
        if len(keys)!=len(set(keys)):return fallback
        indices={}
        for i,row in enumerate(rows):
            if not isinstance(row,dict):continue
            raw=row.get('path')
            if raw in keys:
                if raw in indices:return fallback
                indices[raw]=i
        which=[indices[k] for k in keys]
        if which != list(range(which[0],which[-1]+1)):return fallback
        seconds=[_seconds(rows[i].get('dur')) for i in which]
        if any(t is None for t in seconds):return fallback
        total=sum(seconds) if available is None else available
        # Reject a legacy estimate whose segment timing does not reach the known clip end.
        if total < clip_end - .5:return fallback
        if total >= clip_end + max(EXTENSIONS.values()) + MARGIN:return original,total
        last=Path(original[-1])
        series=re.fullmatch(r'seg_(\d{6,})\.ts',last.name)
        connection=last.parent
        if not series or not connection.resolve().is_relative_to(Path(session).resolve()):return original,total
        prior=int(series[1])
        if rows[which[-1]].get('connection')!=connection.name:return original,total
        for row in rows[which[-1]+1:which[-1]+5]:
            if not isinstance(row,dict) or row.get('connection')!=connection.name:break
            path=Path(row['path'])
            match=re.fullmatch(r'seg_(\d{6,})\.ts',path.name)
            if not match or int(match[1])!=prior+1 or path.parent!=connection or path.is_symlink():break
            try:
                st=path.stat()
                if not path.is_file() or st.st_size<188 or not path.resolve(strict=True).is_relative_to(connection.resolve()):break
            except OSError:break
            segment=_seconds(row.get('dur'))
            if segment is None:break
            original.append(path);total+=segment;prior+=1
            if total>=clip_end+max(EXTENSIONS.values())+MARGIN:break
        return original,total
    except (OSError,ValueError,TypeError,KeyError,IndexError):
        return fallback

def actions(window,session):
    if not window:return []
    manifest,files=window
    _,total=_window_sources(manifest,files,session)
    end=float(manifest['offset'])+float(manifest['duration'])
    return [name for name,value in EXTENSIONS.items() if total >= end+value+MARGIN and float(manifest['duration'])+value<=600]

def with_extension(window,session,mode):
    if mode not in EXTENSIONS:return window
    if not window:raise EditSourceUnavailable(MISSING_TAIL)
    manifest,files=window
    source,total=_window_sources(manifest,files,session)
    requested=float(manifest['duration'])+EXTENSIONS[mode]
    if requested>600 or total<float(manifest['offset'])+requested+MARGIN:raise EditSourceUnavailable(MISSING_TAIL)
    return {**manifest,'duration':requested},source
