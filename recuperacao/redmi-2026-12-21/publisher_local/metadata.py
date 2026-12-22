"""Ground publication captions in the actual clip transcript, never invent events."""
import contextlib
from collections import Counter
import re
import unicodedata

GENERIC=('trecho da transmissão','destaque de áudio da transmissão','momento marcado por você','destaque da live','melhor momento da live')
STOP=set('a o as os e de da do das dos em no na nos nas um uma uns umas que se por para com sem eu tu ele ela eles elas nós voces vocês isso isto aqui ali lá tem tava está tá foi era vai vou não sim cara mano gente muito mais bem como quando porque mas então só já assim todo toda esse essa aquele aquela meu minha seu sua ser fazer coisa vezes agora'.split())
TOPICS={'#GTA':['gta','los santos','grand theft auto'],'#Minecraft':['minecraft','creeper','nether'],'#Valorant':['valorant','spike','vandal'],'#Fortnite':['fortnite','battle royale'],'#Futebol':['futebol','pênalti','penalti','goleiro','gol'],'#GTA RP':['gta rp','roleplay']}
def clean(v):
    return ' '.join(str(v or '').split())
def normalized(v):
    return ''.join(c for c in unicodedata.normalize('NFKD',v.casefold()) if not unicodedata.combining(c))
def words(v):
    return re.findall(r'[a-záéíóúâêôãõç0-9]+',v.casefold())
def meaningful(v):
    return [w for w in words(v) if len(w)>2 and w not in STOP]
def repetitive(text):
    tokens=words(text)
    if len(tokens)<8:return False
    counts=Counter(tokens)
    if len(tokens)>=12 and len(counts)/len(tokens)<0.30:return True
    for n in (2,3,4):
        grams=Counter(tuple(tokens[i:i+n]) for i in range(len(tokens)-n+1))
        if grams and max(grams.values())>=3 and max(grams.values())*n>=0.40*len(tokens):
            return True
    return False

def usable_segment(text):
    return len(words(text))>=5 and len(set(meaningful(text)))>=4 and not repetitive(text)

def usable_fragments(text):
    """Salvage distinct complete clauses from noisy speech; don't invent words."""
    text=str(text or '')
    if usable_segment(text):return clean(text)
    parts=re.split(r'(?<=[.!?])\s+|\n+',text)
    kept=[];seen=set()
    for part in parts:
        part=clean(part)
        key=normalized(part)
        if key in seen or repetitive(part):continue
        if len(words(part))>=4 and len(set(meaningful(part)))>=3:
            kept.append(part);seen.add(key)
    return ' '.join(kept)

def source_transcript(q,ident):
    """The renderer already transcribes the exact exported clip, when available."""
    from publisher_local.queue_local import connect_source
    with contextlib.closing(connect_source(q.source)) as db:
        cols={r[1] for r in db.execute('PRAGMA table_info(clips)')}
        if 'transcript' not in cols:return ''
        row=db.execute('SELECT transcript FROM clips WHERE id=?',(ident,)).fetchone()
    return usable_fragments(row[0] or '') if row else ''

def reusable_transcript(text,duration):
    # Avoid skipping an entire two-minute clip for a single short sentence.
    return not repetitive(text) and len(words(text))>=max(24,int(duration/4)) and len(set(meaningful(text)))>=12

def generic(title,name):
    t=normalized(clean(title))
    n=normalized(clean(name))
    return not t or t==n or any(normalized(x) in t for x in GENERIC)
def limit(v,n):
    if len(v)<=n:return v
    return v[:n].rsplit(' ',1)[0] or v[:n]
def suggest(title,name,transcript):
    name=clean(name)[:70]
    title=clean(title)
    transcript=clean(transcript)[:12000]
    if repetitive(transcript):transcript=''
    # A literal excerpt (not a fabricated event description).
    parts=re.split(r'(?<=[.!?])\s+',transcript)
    if len(parts)==1 and len(words(transcript))>40:
        w=transcript.split()
        parts=[' '.join(w[i:i+18]) for i in range(0,len(w),18)]
    valid=[p for p in parts if 5<=len(words(p))<=45 and usable_segment(p) and len(p)<=320]
    def score(p):
        return len(set(meaningful(p)))+min(4,len(set(meaningful(p))&set(meaningful(title))))+(1 if '?' in p or '!' in p else 0)
    excerpt=max(valid,key=score,default='')
    evidence=transcript or (title if not generic(title,name) else '')
    tags=[]
    tag=re.sub(r'[^a-zA-Z0-9_áéíóúâêôãõç]','',name)
    if tag:tags.append('#'+tag)
    norm=normalized(evidence)
    for label,terms in TOPICS.items():
        if any(re.search(r'\b'+re.escape(normalized(t))+r'\b',norm) for t in terms):
            tags.append(label.replace(' ',''))
    tags+=['#Clipes','#Lives']
    tags=list(dict.fromkeys(tags))[:5]
    if excerpt:
        # Label as transcription rather than claiming a speaker or exact quotation.
        head=limit(title,120) if not generic(title,name) else 'Trecho da live'+(' de '+name if name else '')
        if normalized(excerpt) not in normalized(head):
            head+=' — '+limit(excerpt,190)
        return {'caption':head+'\n'+' '.join(tags),'context':'transcript','excerpt':limit(excerpt,260)}
    if not generic(title,name):
        head=limit(title,160)
        if name and normalized(name) not in normalized(head):head+=' — '+name
        return {'caption':head+'\n'+' '.join(tags),'context':'title','excerpt':''}
    return {'caption':' '.join(tags),'context':'missing','excerpt':''}

def context_map(q,ids):
    """Read-only source, compatibility with older schemas, local transcript cache bound to digest."""
    if not ids:return {}
    from publisher_local.queue_local import connect_source,source_identity
    q.db.execute('CREATE TABLE IF NOT EXISTS publication_transcripts(clip_id TEXT PRIMARY KEY,digest TEXT NOT NULL,text TEXT NOT NULL)')
    q.db.commit()
    cache={r['clip_id']:(r['digest'],r['text']) for r in q.db.execute('SELECT * FROM publication_transcripts')}
    result={}
    with contextlib.closing(connect_source(q.source)) as db:
        cols={r[1] for r in db.execute('PRAGMA table_info(clips)')}
        transcript='transcript' if 'transcript' in cols else "'' AS transcript"
        for ident in ids:
            r=db.execute('SELECT * FROM clips WHERE id=?',(ident,)).fetchone()
            if not r:continue
            local=q.db.execute('SELECT digest FROM clips WHERE id=?',(ident,)).fetchone()
            cached=cache.get(ident)
            text=(r['transcript'] or '') if 'transcript' in cols else ''
            if cached and local and cached[0]==local['digest'] and not repetitive(cached[1]) and (repetitive(text) or len(set(meaningful(cached[1])))>len(set(meaningful(text)))):text=cached[1]
            result[ident]=suggest(r['title'],source_identity(db,r),text)
    return result
