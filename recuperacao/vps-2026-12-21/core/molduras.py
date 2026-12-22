"""One durable CortaLive visual style per new isolated render, never an extra encode."""
from contextlib import closing
from functools import lru_cache
from pathlib import Path
import re
import shutil
import sqlite3
import struct

FLAG='vps-molduras.enabled'
STYLES=('01-grafite','02-pulse','03-brasa','04-prisma','05-ambar','06-carbono',
        '07-onda-azul','08-cobre','09-aurora','10-vidro')


def choose(data,clip_id):
    if not isinstance(clip_id,str) or not re.fullmatch('[a-f0-9]{32}',clip_id):
        raise ValueError('ID de moldura inválido')
    with closing(sqlite3.connect(Path(data)/'moldura-rotation.sqlite3',timeout=4)) as c:
        c.execute('''CREATE TABLE IF NOT EXISTS moldura_assignment(
                  ordinal INTEGER PRIMARY KEY AUTOINCREMENT, clip_id TEXT NOT NULL UNIQUE)''')
        with c:
            c.execute('BEGIN IMMEDIATE')
            row=c.execute('SELECT ordinal FROM moldura_assignment WHERE clip_id=?',(clip_id,)).fetchone()
            position=row[0] if row else c.execute('INSERT INTO moldura_assignment(clip_id) VALUES(?)',(clip_id,)).lastrowid
    return STYLES[(position-1)%len(STYLES)]


def _png(path,width,height):
    if not path.is_file() or path.is_symlink():raise OSError('Arquivo de moldura indisponível')
    with path.open('rb') as p: h=p.read(33)
    if (len(h)!=33 or h[:16]!=b'\x89PNG\r\n\x1a\n\0\0\0\rIHDR'
        or tuple(struct.unpack('>IIBB',h[16:26]))!=(width,height,8,6)):
        raise OSError('Moldura não é um PNG RGBA no tamanho previsto')


def prepare(data,assets,scratch,clip_id,editing):
    data,assets,scratch=map(Path,(data,assets,scratch))
    if editing or not (data/FLAG).is_file():return None
    src=assets/'molduras'
    for s in STYLES:
        _png(src/(s+'.png'),720,1280)
        _png(src/(s+'-seam.png'),720,40)
    style=choose(data,clip_id)
    shutil.copyfile(src/(style+'.png'),scratch/'moldura-frame.png')
    shutil.copyfile(src/(style+'-seam.png'),scratch/'moldura-seam.png')
    return style


@lru_cache(maxsize=96)
def _quality_mask(start,end,drop_start,drop_end):
    import numpy as np
    y,x=np.ogrid[:128,:72]
    # Exclude fixed decoration; the approved PNGs only use margins and
    # brand corners. Keep the whole center available for darkness tests.
    eligible=(y>=max(2,start))&(y<min(124,end))&(x>=2)&(x<70)
    eligible&=~((y<22)&(x>=49))
    eligible&=~((y>=113)&(x<35))
    eligible&=~((y>=drop_start)&(y<drop_end))
    eligible.flags.writeable=False
    return eligible


def quality_pixels(frame,drop_start,drop_end,*,start=0,end=124):
    return frame[_quality_mask(start,end,drop_start,drop_end)]
