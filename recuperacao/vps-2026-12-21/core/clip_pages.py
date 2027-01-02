"""Bounded keyset navigation; totals are independent of loaded cards."""
import math,re,os,json
from pathlib import Path
WHERE="coalesce(source_platform,'')<>'hybrid'"

def count(qry):
    return int(qry('SELECT count(*) AS n FROM clips WHERE '+WHERE,(),True)['n'])

def page(qry,params):
    if set(params)-{'before','id'} or bool(params.get('before'))!=bool(params.get('id')) or any(len(v)!=1 for v in params.values()):
        raise ValueError('Página inválida')
    extra=''; a=()
    if params:
        before=float(params['before'][0]); cid=params['id'][0]
        if not math.isfinite(before) or before<0 or not re.fullmatch(r'[a-f0-9]{32}',cid):raise ValueError('Página inválida')
        extra=' AND (created<? OR (created=? AND id<?))';a=(before,before,cid)
    rows=qry('SELECT * FROM clips WHERE '+WHERE+extra+' ORDER BY created DESC,id DESC LIMIT 51',a)
    shown=rows[:50]
    nxt={'before':repr(shown[-1]['created']),'id':shown[-1]['id']} if len(rows)>50 else None
    attach_audience(shown)
    return {'clips':shown,'next':nxt,'total_clips':count(qry)}


def attach_audience(rows,root=None):
    if root is None:
        data=os.environ.get('CORTALIVE_DATA')
        if not data:return
        root=Path(data)
    from .virtual_audience import validate_report
    for row in rows:
        try:
            ident=row['id']
            if not re.fullmatch('[a-f0-9]{32}',ident):continue
            p=root/'virtual-audience'/(ident+'.json')
            if p.is_symlink() or not p.is_file() or p.stat().st_size>32000:continue
            r=json.loads(p.read_text(encoding='utf-8'))
            if validate_report(r,ident,r.get('sha256'),row['duration']):
                row['virtual_audience']={k:v for k,v in r.items() if k!='stamp'}
        except (OSError,ValueError,TypeError,KeyError):continue
