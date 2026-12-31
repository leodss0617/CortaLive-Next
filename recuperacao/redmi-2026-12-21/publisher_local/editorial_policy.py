"""Only an independent, digest-bound editorial grade can qualify a final clip."""
import contextlib,json,math,re,sqlite3,time
from publisher_local.queue_local import connect_source,score_publishable,clip_path
VERSION='editorial-frames-speech-v1'
FIELDS={'editorial_score':'REAL','editorial_activity':'REAL','editorial_digest':"TEXT DEFAULT ''",'editorial_state':"TEXT DEFAULT 'PENDING'",'editorial_reason':"TEXT DEFAULT ''",'editorial_version':"TEXT DEFAULT ''",'editorial_reviewed_at':'REAL DEFAULT 0','editorial_proof':"TEXT DEFAULT ''"}
def required(q):return (q.source/'editorial-score-required.enabled').is_file()
def minimum(q):
    if not required(q):return 85
    row=q.db.execute("SELECT value FROM settings WHERE key='editorial_minimum_score'").fetchone()
    try:
        val=int(row[0]) if row else 85
        return val if 0<=val<=100 else 85
    except (ValueError,TypeError):return 85
def set_minimum(q,value):
    if not required(q):raise ValueError('Avaliação editorial não configurada.')
    if type(value) is not int or not 0<=value<=100:raise ValueError('Informe uma nota inteira de 0 a 100.')
    with q.db:q.db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('editorial_minimum_score',?)",(str(value),))
    return value
def meets_minimum(value,threshold):
    return type(value) in (int,float) and math.isfinite(value) and threshold<value<=100
def score(q,ident,sha,raw):
    if not required(q):return raw if score_publishable(raw) else None
    with contextlib.closing(connect_source(q.source)) as c:
        try:r=c.execute('SELECT editorial_score,editorial_state,editorial_digest,editorial_version FROM clips WHERE id=?',(ident,)).fetchone()
        except sqlite3.OperationalError:return None
    if r and r['editorial_state']=='REVIEWED' and r['editorial_digest']==sha and r['editorial_version']==VERSION and meets_minimum(r['editorial_score'],minimum(q)):return r['editorial_score']
    return None
def details(q):
    if not required(q):return {}
    with contextlib.closing(connect_source(q.source)) as c:
        try:return {r['id']:dict(r) for r in c.execute('SELECT id,'+','.join(FIELDS)+' FROM clips')}
        except sqlite3.OperationalError:return {}
def sync(q,rows):
    if not required(q):return 0
    with contextlib.closing(sqlite3.connect(q.source/'next.sqlite3',timeout=10)) as c,c:
        c.row_factory=sqlite3.Row
        c.execute('BEGIN IMMEDIATE')
        cols={r[1] for r in c.execute('pragma table_info(clips)')}
        for k,v in FIELDS.items():
            if k not in cols:c.execute('ALTER TABLE clips ADD COLUMN '+k+' '+v)
        count=0
        for r in rows:
            if not isinstance(r,dict):continue
            ident=r.get('id'); sha=r.get('editorial_digest'); grade=r.get('editorial_score'); t=r.get('editorial_reviewed_at')
            if not isinstance(ident,str) or not re.fullmatch('[a-f0-9]{32}',ident) or not isinstance(sha,str) or not re.fullmatch('[a-f0-9]{64}',sha) or r.get('editorial_version')!=VERSION or r.get('editorial_state') not in ('REVIEWED','UNCERTAIN') or type(grade) not in (float,int) or not math.isfinite(grade) or not 0<=grade<=100 or type(t) not in (int,float) or not math.isfinite(t) or not 0<t<=time.time()+300:continue
            if r['editorial_state']=='UNCERTAIN' and grade>84:continue
            local=c.execute("SELECT c.filename,c.editorial_reviewed_at,r.sha256,r.size FROM clips c JOIN vps_delivery_receipts r ON c.id=r.id WHERE c.id=? AND c.delivery_origin='vps'",(ident,)).fetchone()
            if not local or local['filename']!=ident+'.mp4' or r.get('filename')!=local['filename'] or local['sha256']!=sha or t<=float(local['editorial_reviewed_at'] or 0):continue
            try:
                p=clip_path(q.source,local['filename'])
                if p.is_symlink() or p.stat().st_size!=local['size']:continue
            except (OSError,ValueError):continue
            vals=[r.get(k) for k in FIELDS]
            c.execute('UPDATE clips SET '+','.join(k+'=?' for k in FIELDS)+' WHERE id=?',(*vals,ident));count+=1
        return count

def reviewed_metadata(grade,sha,name,current_title):
    """A digest-bound suggestion, not an authorization or editorial grade."""
    if not isinstance(grade,dict) or not isinstance(sha,str) or not re.fullmatch('[a-f0-9]{64}',sha):return None
    if grade.get('editorial_digest')!=sha or grade.get('editorial_version')!=VERSION or grade.get('editorial_state') not in ('REVIEWED','UNCERTAIN'):return None
    try:proof=json.loads(grade.get('editorial_proof') or '{}')
    except (TypeError,ValueError):return None
    if not isinstance(proof,dict):return None
    m=proof.get('metadata')
    if not isinstance(m,dict) or m.get('version')!='editorial-metadata-v1' or m.get('source_title')!=current_title:return None
    conf=m.get('confidence');title=m.get('title');caption=m.get('caption')
    if type(conf) not in (float,int) or not math.isfinite(conf) or not .9<=conf<=1:return None
    if not isinstance(title,str) or not 6<=len(title)<=90 or not re.fullmatch(r"[\w À-ÿ.,?!:;·–-]+",title):return None
    if not isinstance(caption,str) or not caption.startswith(title+'\n') or '\n' in caption[len(title)+1:]:return None
    tag=re.sub(r'[^\w]','',str(name or ''))[:40]
    if not tag:return None
    categories={'gameplay':'#Gameplay','reaction':'#Reacao','irl':'#IRL','conversation':'#Conversa','other':''}
    category=m.get('category')
    if not isinstance(category,str) or category not in categories:return None
    tags=['#'+tag]+([categories[category]] if categories[category] else [])+['#Clipes','#Lives']
    if caption.splitlines()[-1]!=' '.join(dict.fromkeys(tags)):return None
    for field,maximum in (('speech_ids',proof.get('speech_lines')),('frame_ids',proof.get('samples'))):
        ids=m.get(field)
        if type(maximum) is not int or not isinstance(ids,list) or any(type(x) is not int or not 1<=x<=maximum for x in ids) or len(set(ids))<2:return None
    return {'title':title,'caption':caption}
