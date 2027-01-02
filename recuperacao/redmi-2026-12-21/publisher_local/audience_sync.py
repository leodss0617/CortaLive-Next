"""Receive local simulated-audience reports from the already-paired VPS."""
import json,os,re,tempfile
from pathlib import Path
from core.virtual_audience import validate_report
def read_report(home,ident,digest,duration):
    try:
        if not re.fullmatch('[a-f0-9]{32}',ident):return None
        p=Path(home)/'virtual-audience'/(ident+'.json')
        if p.is_symlink() or not p.is_file() or p.stat().st_size>32000:return None
        r=json.loads(p.read_text(encoding='utf-8'))
        return r if validate_report(r,ident,digest,duration) else None
    except (OSError,ValueError,TypeError):return None
def sync_reports(q,records):
    existing={r['id']:dict(r) for r in q.db.execute("SELECT id,digest,duration FROM clips WHERE state IN ('REVIEW','READY','PUBLISHED','DRAFT','HOLD','SUBMITTED')")}
    home=q.home/'virtual-audience'
    count=0
    for item in records:
        if not isinstance(item,dict):continue
        ident=item.get('id');r=item.get('virtual_audience')
        if not isinstance(ident,str) or ident not in existing:continue
        row=existing[ident]
        if not validate_report(r,ident,row['digest'],row['duration']):continue
        if read_report(q.home,ident,row['digest'],row['duration'])==r:continue
        home.mkdir(mode=0o700,exist_ok=True)
        with tempfile.NamedTemporaryFile(mode='w',dir=home,delete=False,encoding='utf-8') as f:
            json.dump(r,f,ensure_ascii=False,separators=(',',':'));name=f.name
        os.replace(name,home/(ident+'.json'));count+=1
    return count
