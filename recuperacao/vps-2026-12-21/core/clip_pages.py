"""Bounded keyset navigation; totals are independent of loaded cards."""
import math,re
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
    return {'clips':shown,'next':nxt,'total_clips':count(qry)}
