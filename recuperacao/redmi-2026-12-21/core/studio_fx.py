"""Allowlisted Studio scene effects and duration-preserving transitions."""
from .studio_speed import scene_length

from math import isfinite
from unicodedata import category, normalize

EFFECTS = {
    'original': '',
    'cinema': 'eq=contrast=1.08:saturation=.76:brightness=-.025',
    'noir': 'eq=contrast=1.32:saturation=0:brightness=-.025',
    'pastel': 'eq=contrast=.85:saturation=.73:brightness=.065',
    'detail': 'eq=contrast=1.18:saturation=1.02:brightness=.025',
    'camcorder': 'eq=contrast=.90:saturation=.66:brightness=.035',
    'soft': 'eq=contrast=.88:saturation=.82',
    'contrast': 'eq=contrast=1.14:saturation=1.14',
    'vivid': 'eq=contrast=1.08:saturation=1.50',
    'retro': 'eq=brightness=.075:contrast=.78:saturation=.55',
    'cold': ('format=rgb24,colorchannelmixer=rr=.86:gg=1:bb=1.26,format=yuv420p'),
    'dream': 'gblur=sigma=2,eq=brightness=.055:saturation=1.22',
    'mono': 'eq=saturation=0',
    'warm': ('format=rgb24,colorchannelmixer=rr=.66615:rg=.42295:rb=.10395'
             ':gr=.19195:gg=.8274:gb=.0924:br=.1496:bg=.2937:bb=.52205,format=yuv420p'),
}
TRANSITIONS = {'cut': None, 'black': 'black', 'white': 'white', 'blue': '0x173661', 'rose': '0xb42352', 'amber': '0xff9429', 'cinematic': 'black', 'flash_soft': 'white', 'mint': '0x247c6d'}
TRANSITION_HALF = {'cinematic': .50, 'flash_soft': .12, 'mint': .32}

def music_fades(row):
    # Normalize optional fades without adding fields to legacy projects.
    from math import isfinite
    limit = (row['end'] - row['start']) / 2
    fields = {}
    for name in ('fade_in', 'fade_out'):
        v = row.get(name, 0)
        if type(v) not in (int, float) or not isfinite(v) or not 0 <= v <= 5:
            raise ValueError('Transição da trilha deve ter entre 0 e 5 segundos')
        if v:
            fields[name] = round(min(v, limit), 6)
    return fields

def music_fade_filters(row):
    effect = music_fades(row)
    if not effect:
        return ''
    duration = row['end'] - row['start']
    seq = ['asetpts=PTS-STARTPTS']
    if effect.get('fade_in'):
        seq.append(f'afade=t=in:st=0:d={effect["fade_in"]:.6f}')
    if effect.get('fade_out'):
        d = effect['fade_out']
        seq.append(f'afade=t=out:st={duration-d:.6f}:d={d:.6f}')
    return ',' + ','.join(seq)

TITLE_COLORS = {'gold': '0xffd64e', 'white': '0xffffff'}

def scene_title(row):
    value = row.get('title')
    if value is None:
        return None
    if not isinstance(value, dict) or not isinstance(value.get('text'), str) or len(value['text']) > 256:
        raise ValueError('Título deve ser um texto curto')
    message = ' '.join(normalize('NFC', value['text']).split())
    if not message:
        return None
    if len(message) > 32 or any(category(c).startswith('C') for c in message):
        raise ValueError('Use até 32 caracteres visíveis no título')
    color = value.get('color', 'gold')
    duration = value.get('duration', 3)
    if not isinstance(color, str) or color not in TITLE_COLORS:
        raise ValueError('Cor de título inválida')
    if type(duration) not in (int, float) or not isfinite(duration) or not .2 <= duration <= 10:
        raise ValueError('Use entre 0,2 e 10 segundos no título')
    return {'text': message, 'color': color, 'duration': duration}

def style_fields(row, first=False):
    effect = row.get('effect', 'original')
    transition = row.get('transition', 'cut')
    if not isinstance(effect, str) or effect not in EFFECTS:
        raise ValueError('Efeito inválido')
    if not isinstance(transition, str) or transition not in TRANSITIONS:
        raise ValueError('Transição inválida')
    title = scene_title(row)
    options = {'title': title} if title else {}
    if effect != 'original':
        options['effect'] = effect
    if not first and transition != 'cut':
        options['transition'] = transition
    return options

def filters(rows, i):
    row = rows[i]
    norm = style_fields(row, i == 0)
    result = []
    if norm.get('effect'):
        result.append(EFFECTS[norm['effect']])
    current = scene_length(row)
    for direction, neighbor, incoming in (
        ('in', i-1, norm.get('transition')),
        ('out', i+1, style_fields(rows[i+1]).get('transition') if i+1 < len(rows) else None),
    ):
        color = TRANSITIONS.get(incoming)
        if color and 0 <= neighbor < len(rows):
            half = min(TRANSITION_HALF.get(incoming, .25), current/4, scene_length(rows[neighbor])/4)
            start = 0 if direction == 'in' else current-half
            result.append(f'fade=t={direction}:st={start:.6f}:d={half:.6f}:color={color}')
    return ',' + ','.join(result) if result else ''
