"""Short manually edited Studio titles. User text never enters filter syntax."""

from pathlib import Path
import re
from .studio_fx import TITLE_COLORS, scene_title
from .studio_speed import scene_length

_FONT_CANDIDATES = (
    '/system/fonts/Roboto-Regular.ttf',
    '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
    '/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf',
)
_SAFE_FILTER_PATH = re.compile(r'/[A-Za-z0-9_./-]+\Z')

def title_events(rows):
    events, offset = [], 0.0
    for row in rows:
        span = scene_length(row)
        title = scene_title(row)
        if title:
            duration = min(title['duration'], span)
            if duration > 0:
                events.append((title, offset, offset + duration))
        offset += span
    return events

def add_title_filters(graph, previous, events, directory, width, height):
    font = next((f for f in _FONT_CANDIDATES if Path(f).is_file()), None)
    if font is None:
        raise ValueError('Fonte para títulos não disponível neste motor')
    for i, (title, start, stop) in enumerate(events):
        textfile = directory / f'scene-{i}.txt'
        if not _SAFE_FILTER_PATH.fullmatch(str(textfile)):
            raise ValueError('O motor não tem pasta temporária compatível para títulos')
        textfile.write_text(title['text'], encoding='utf-8')
        size = max(8, int(min(width*.075, height*.12, width*.84/len(title['text']))))
        border, shadow = max(1, int(size*.065)), max(1, int(size*.085))
        label = f'with_title{i}'
        graph.append(
            f"[{previous}]drawtext=fontfile={font}:textfile={textfile}:expansion=none:"
            f"fontsize={size}:fontcolor={TITLE_COLORS[title['color']]}:bordercolor=black@0.92:"
            f"borderw={border}:shadowcolor=black@0.72:shadowx=0:shadowy={shadow}:"
            f"x=(w-tw)/2:y=(h-th)/2:enable='gte(t,{start:.6f})*lt(t,{stop:.6f})'[{label}]"
        )
        previous = label
    return previous
