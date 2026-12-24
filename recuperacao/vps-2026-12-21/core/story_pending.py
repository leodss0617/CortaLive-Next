"""Conservative opening/continuation guard at the legacy 5-minute boundary.
A repeated topic plus two distinct explicit upcoming actions is a veto, never
a positive assertion that an arbitrary story has finished.
"""
from dataclasses import dataclass
from pathlib import Path
import math,re,json,os,tempfile
from .clip_series import norm,words
from . import story_cursor
ID=re.compile(r'^[a-f0-9]{32}$')
INTENT=re.compile(r'\b(?:vou|vamos|bora|quero|posso|deixa eu|preciso)\s+(?:agora\s+)?(?:comecar|mostrar|revelar|testar|ver|abrir|explicar|contar|conferir|apresentar|experimentar|fazer|montar|jogar|provar|ensinar)\b')
OPEN=re.compile(r'\b(?:mostra|mostrar|revelar|exibir|colecao|apresentar|explicar|contar|come[cç]ar|testar|experimentar|provar|ensinar)\b')
BEGIN=re.compile(r'\b(?:deixa eu comecar|vamos comecar|bora comecar|vou comecar|comeca (?:aqui|por)|comecar por|primeiro vou|primeira coisa|vamos la)\b')
NEG=re.compile(r'\b(?:nao vou|nao vamos|nao quero|nao posso|talvez|se eu|se a gente|quem sabe|ja mostrei|ja terminei)\b')
GENERIC={'mostrar','mostra','revelar','exibir','colecao','apresentar','explicar','contar','comecar','testar','experimentar','provar','ensinar','começa','comeca','senhores','entrada','considero','alguns','paradas','parada','deixa','ligado','direito','fazer','agora','primeiro','primeira'}
@dataclass(frozen=True)
class Pending:
    early:float
    not_before:float
    topics:tuple

def _topics(t):
    return {w[:-1] if len(w)>4 and w.endswith('s') else w for w in words(t) if w not in GENERIC and len(w)>=5}

def detect(spans,duration):
    if not isinstance(duration,(int,float)) or not math.isfinite(duration) or not 295<=duration<=301:return None
    rows=sorted((float(a),float(b),norm(t)) for a,b,t in spans if isinstance(t,str) and isinstance(a,(int,float)) and isinstance(b,(int,float)) and 0<=a<b<=duration+.1)
    early=[(a,b,t) for a,b,t in rows if a<=45 and OPEN.search(t) and not NEG.search(t)]
    # A trailing conversational tag ('tá?', 'né?') isn't a question about
    # whether to start. Keep only the declarative portion after a prior question.
    tail=[]
    for a,b,t in rows:
        if a<duration-40:continue
        q=re.sub(r'[, ]+(?:ta|ne|entendeu|beleza)\?\s*$', '',t)
        if q.endswith('?'):continue
        q=q.rsplit('?',1)[-1].strip()
        if q and not NEG.search(q):tail.append((a,b,q))
    intents=[(a,b,t) for a,b,t in tail if INTENT.search(t)]
    starts=[(a,b,t) for a,b,t in tail if BEGIN.search(t)]
    # Distinct utterances, not a single ambiguous declaration.
    pair=max((x for x in starts if any(abs(x[0]-y[0])>=2 and y[0]<=x[1] for y in intents)),default=None,key=lambda x:x[1])
    if not early or not pair or duration-pair[1]>12:return None
    shared=set().union(*(_topics(t) for _,_,t in early)) & set().union(*(_topics(t) for _,_,t in tail))
    if not shared:return None
    first=min(a for a,b,t in early if _topics(t)&shared)
    # The last confirmed opening is a lower bound for any subsequent result.
    return Pending(first,min(duration,pair[1]),tuple(sorted(shared)))

def deferred_ids(folder):
    # Only new explicit marker/checkpoint pairs, not the older disabled pilot.
    out=set()
    for p in Path(folder).glob('story-deferred-*.json'):
        cid=p.name.removeprefix('story-deferred-').removesuffix('.json')
        if not ID.fullmatch(cid):continue
        try:
            d=json.loads(p.read_text())
            state=story_cursor.load(p.with_name('single-auto-'+cid+'.json'))
            if d.get('id')==cid and d.get('v')==1 and state.clip_id==cid and state.not_before is not None:out.add(cid)
        except (OSError,ValueError,KeyError,TypeError):continue
    return out

def defer(data,jid,cid,files,offset,duration,score,pending):
    from .clip_series import source_position
    if not ID.fullmatch(jid) or not ID.fullmatch(cid) or pending is None:return False
    folder=Path(data)/'sessions'/jid
    if not folder.is_dir():return False
    current=deferred_ids(folder)
    if cid in current:return True
    if current:return False
    position,connection=source_position(folder,files,offset)
    if position is None or not connection:return False
    resolved=[Path(x).resolve(strict=True) for x in files]
    if not resolved or any(not p.is_file() or not p.is_relative_to(folder.resolve()) for p in resolved):return False
    state_path=folder/('single-auto-'+cid+'.json')
    marker=folder/('story-deferred-'+cid+'.json')
    with story_cursor._lock(folder/'story-deferred-pool'):
        if cid in deferred_ids(folder):return True
        if deferred_ids(folder) or state_path.exists() or marker.exists():return False
        state=story_cursor.open_story(state_path,position,connection,float(score),cid,
            not_before=position+pending.not_before,review_from=position+max(0,duration-55))
        fd,tmp=tempfile.mkstemp(prefix='.story-deferred-',dir=folder)
        try:
            with os.fdopen(fd,'w',encoding='utf8') as f:
                json.dump({'v':1,'id':cid,'left':position,'not_before':state.not_before,'topics':pending.topics},f,allow_nan=False)
                f.flush();os.fsync(f.fileno())
            os.replace(tmp,marker)
            descriptor=os.open(folder,os.O_RDONLY|os.O_DIRECTORY)
            try:os.fsync(descriptor)
            finally:os.close(descriptor)
        except BaseException:
            if not marker.exists() and story_cursor.load(state_path)==state:state_path.unlink()
            raise
        finally:Path(tmp).unlink(missing_ok=True)
    return True
