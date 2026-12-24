"""Identify consecutive excerpts by position in the original capture."""
import json
import re
from math import isfinite
from pathlib import Path


def source_position(folder, files, offset):
    # Persisted retry manifests use canonical paths while capture history
    # may use a trusted parent alias (/var/lib/cortalive). Compare canonical
    # identities inside the SAME managed capture; never bridge a gap.
    try:
        root=Path(folder).resolve(strict=True)
        paths=[Path(p).resolve() for p in files]
        if not paths or any(not p.is_relative_to(root) or p.parent!=paths[0].parent for p in paths):return None,None
        records=json.loads((root/'capture-timeline.json').read_text(encoding='utf8'))
        cursor=0.0
        for index,item in enumerate(records):
            if Path(item['path']).resolve()==paths[0]:
                window=records[index:index+len(paths)]
                connection=paths[0].parent.name
                if len(window)!=len(paths) or [Path(row['path']).resolve() for row in window]!=paths or any(row.get('connection',connection)!=connection for row in window):
                    return None,None
                lengths=[float(row['dur']) for row in window]
                offset=float(offset)
                if all(isfinite(v) and v>0 for v in lengths) and isfinite(offset) and 0<=offset<sum(lengths):
                    return cursor+offset,connection
                return None,None
            duration=float(item['dur'])
            if not isfinite(duration) or duration<=0:break
            cursor+=duration
    except (OSError,ValueError,IndexError,TypeError,KeyError,RuntimeError):pass
    return None,None


# No temporal-only matches. Normalize Portuguese accents and ignore generic speech.
import unicodedata

IGNORE=set("""agora ainda assim corte gente isso mais mesmo muito para porque quando
streamer tambem aqui nossa cara mano voce voces sobre essa esse esta este estava
entao coisa coisas fazer fica ficou tinha tenho vamos falar falou disse dizer
transmissao live clipe destaque trecho audio momento reacao reagindo parte final
video canal jogo jogando parece sempre realmente depois antes tudo nada como
qual cada outro outra muito mesmo aquele aquela onde acho sabe certo beleza
terminou acabou historia assunto assunto encerrar encerrou terminou finalizar
finalizou finalmente pronto obrigado pessoal""".split())
GENERIC=re.compile(r'^(?:destaque de audio|trecho da transmissao|corte sem titulo|destaque da live|clipe)(?:\b|$)')
END=re.compile(r'\b(?:acabou (?:a|essa|esta) historia|(?:essa|esta|a) historia (?:acabou|terminou)|fim da historia|(?:encerramos|terminamos|concluimos) (?:essa|esta|a) historia)\b')

def norm(text):
    return ''.join(c for c in unicodedata.normalize('NFKD', str(text or '').casefold())
                   if not unicodedata.combining(c))

def words(text):
    return set(re.findall(r'[^\W\d_]{4,}', norm(text))) - IGNORE

def title_words(row):
    title=norm(row.get('title'))
    if GENERIC.match(title) or 'trecho da transmissao' in title:
        return set()
    return words(title)

def evidence(previous,row):
    a,b=title_words(previous),title_words(row)
    x,y=words(previous.get('transcript')),words(row.get('transcript'))
    common=a & b
    # If both clips contain meaningful speech, it must corroborate the topic.
    if len(x)>=4 and len(y)>=4:
        overlap=x & y
        return ((len(common)>=2 and len(overlap)>=2 and len(common & overlap)>=1)
                or (len(overlap)>=4 and len(overlap)/max(len(x),len(y))>=.35
                    and bool(overlap & (a|b))))
    # With little speech, require strong, specific title agreement.
    return len(common)>=3 and len(common)/max(len(a),len(b),1)>=.75

def ending(row):
    # Stopping a capture or a missing next clip does not prove a story ended.
    tail=norm(row.get('transcript'))[-240:]
    for match in END.finditer(tail):
        before=tail[max(0,match.start()-65):match.start()]
        after=tail[match.end():]
        if re.search(r'\b(?:nao|nunca|nem|sera|quando|se|quase|ainda)\b[^.!?]*$',before):
            continue
        if re.fullmatch(r'[\s.!;,]*',after):
            return True
    return False

def continues(previous,row,gap):
    return (-8<=gap<=35 and row['duration']+gap>5
            and not ending(previous) and evidence(previous,row))

def capture_key(row):
    return (row['job_id'],row['sequence_connection'],row.get('source_platform') or '',
            row.get('source_stream_id') or '',row.get('source_channel_id') or '',
            norm(row.get('source_name') or ''))

def base_title(group):
    for row in group:
        if title_words(row):
            return re.sub(r'\s*[—–-]\s*Parte\s+\d+(?:\s*\(Final\))?$', '',
                          ' '.join(row['title'].split()),flags=re.I)[:160]
    return 'Momento da transmissão'

def history(rows,accepted_links=()):
    series=[]
    group=[]
    def finish():
        if len(group)<2:return
        base=base_title(group)
        closed=ending(group[-1])
        clips=[]
        for i,row in enumerate(group,1):
            label='Parte '+str(i)+(' (Final)' if closed and i==len(group) else '')
            clips.append(dict(row,series_id=group[0]['id'],series_part=i,
                              series_title=base+' — '+label,series_label=label))
        series.append({'id':group[0]['id'],'title':base,'clips':clips,'closed':closed})
    valid=[]
    for raw in rows:
        row=dict(raw)
        try:
            if (not row.get('job_id') or not row.get('sequence_connection') or
                not isfinite(row['sequence_start']) or row['sequence_start']<0 or
                not isfinite(row['duration']) or row['duration']<=0):continue
        except (TypeError,KeyError):continue
        valid.append(row)
    accepted=set()
    for link in accepted_links or ():
        if not isinstance(link,dict):continue
        a,b=link.get('source_id'),link.get('candidate_id')
        evidence_text=link.get('evidence')
        if (isinstance(a,str) and isinstance(b,str) and a!=b and
            link.get('accepted') is True and link.get('provenance')=='gemini-video-v1:human-accepted' and
            type(link.get('confidence')) in (int,float) and isfinite(link['confidence']) and link['confidence']>=0.70 and
            isinstance(evidence_text,str) and evidence_text.strip()):
            accepted.add((a,b));accepted.add((b,a))
    for row in sorted(valid,key=lambda r:(capture_key(r),r['sequence_start'],r['id'])):
        if group:
            previous=group[-1]
            gap=row['sequence_start']-previous['sequence_start']-previous['duration']
            accepted_pair=(previous['id'],row['id']) in accepted
            accepted_continuation=(accepted_pair and -8<=gap<=300 and row['duration']+gap>5
                                   and not ending(previous) and evidence(previous,row))
            if capture_key(previous)!=capture_key(row) or not continues(previous,row,gap) and not accepted_continuation:
                finish()
                group=[]
        group.append(row)
    finish()
    return sorted(series,key=lambda entry:max(c['created'] for c in entry['clips']),reverse=True)

def read_history(conn,accepted_links=()):
    cols={r[1] for r in conn.execute('PRAGMA table_info(clips)')}
    if not {'sequence_start','sequence_connection','job_id'}<=cols:
        return []
    return history(conn.execute('SELECT * FROM clips WHERE sequence_start IS NOT NULL AND sequence_connection IS NOT NULL'),accepted_links)

def title_map(series):
    return {c['id']:c['series_title'] for story in series for c in story['clips']}

def caption_for_series(title,caption):
    # Preserve existing hashtags, but use the shared title; never change stored approvals.
    tags=list(dict.fromkeys(re.findall(r'(?<!\w)#[\w]+',str(caption or ''))))
    return title+('\n'+' '.join(tags) if tags else '')
