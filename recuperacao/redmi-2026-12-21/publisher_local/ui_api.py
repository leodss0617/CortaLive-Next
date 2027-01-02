"""Local UI adapter; no network publication in the engine request thread."""
import contextlib
import sqlite3
import fcntl
import json
import os
import re
import time
from pathlib import Path
from publisher_local.queue_local import Queue,HOME,SOURCE,clip_path,digest,connect_source,audio_render_busy,score_publishable
from publisher_local.zernio_send import creator,get_key,init_submissions
from publisher_local.metadata import context_map,clean,normalized
from publisher_local.safe_caption import conservative_caption

def available(data):
    return data.resolve()==SOURCE.resolve() and (HOME/'zernio.key').is_file()

def context_service_state(q):
    if (q.home/'context.stop').exists():return 'PAUSED'
    p=q.home/'context-worker.lock'
    if not p.is_file():return 'OFFLINE'
    try:
        with p.open('rb') as lock:
            try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:return 'ACTIVE'
    except OSError:return 'UNKNOWN'
    return 'OFFLINE'

def concise_transcript(row,text=''):
    """Keep unverified raw speech as evidence, never as the default caption."""
    evidence=clean(row.get('excerpt',''))
    row.update(context='transcript_only',caption='',excerpt=evidence)

def barber_topic(evidence):
    # Require independent hair/barber vocabulary plus a related term, not
    # the ambiguous word 'corte' by itself. Topic captions assert no outcome.
    norm=normalized(clean(evidence))
    barber=re.findall(r'\b(?:barbeir[oa]s?|barbearia)\b',norm)
    hair=re.findall(r'\bcabelos?\b',norm)
    tools=set(re.findall(r'\b(?:cortes?|maquina|tesoura|orelha|penteado|cadeira|pezinho)\b',norm))
    if not ((barber or hair) and (len(tools)>=2 or barber and hair)):
        return None
    if re.search(r'\bmaquina\s+(?:na|perto da)\s+orelha\b',norm) and re.search(r'\bmedo\b',norm):
        title='O medo da máquina na orelha'
    elif len(barber)>=3:
        title='Histórias de barbeiro'
    else:
        title='Conversa sobre cortes de cabelo'
    return title,'#Barbearia'

def contextual_prompt(evidence):
    # Specific grounded topics, no invented actions or outcomes.
    norm=normalized(clean(evidence))
    barber=barber_topic(evidence)
    if barber:return barber
    for pattern,title,tag in (
        (r'\b(?:desafio|desafios|desafiar)\b','Qual é o desafio?','#Desafio'),
        (r'\bolha\s+(?:essa|esta|aquela)\s+maquina\b','Que máquina é essa?','#Gameplay'),
        (r'\b(?:missao|missoes)\b','Qual é a missão?','#Missao'),
        (r'\b(?:moto|motos|motocicleta)\b','O que acontece com a moto?','#Moto'),
        (r'\b(?:carro|carros|veiculo|veiculos)\b','E esse carro?','#Carros'),
        (r'\b(?:corrida|corridas)\b','Como vai essa corrida?','#Corrida'),
        (r'\b(?:moeda virtual|dinheiro|pagamento)\b','Qual é a questão do dinheiro?','#Gameplay'),
        (r'\b(?:rpg|roleplay|gta)\b','O que acontece no jogo?','#Gameplay'),
    ):
        if re.search(pattern,norm):return title,tag
    return None

def short_context_caption(name,evidence):
    # Use a short, complete literal sentence when possible, otherwise a topic
    # explicitly present in the transcript. Neither asserts an unseen outcome.
    from publisher_local.metadata import meaningful,repetitive,words,usable_fragments
    evidence=usable_fragments(evidence)
    if not evidence:return None
    barber=barber_topic(evidence)
    if barber:
        title,tag=barber
        tags=['#'+re.sub(r'[^\w]','',name)] if name else []
        tags.extend([tag,'#Clipes','#Lives'])
        witnesses=[p for p in re.split(r'(?<=[.!?])\s+|\n+',evidence)
                   if re.search(r'\b(?:barbeir[oa]s?|barbearia|cabelos?|maquina\s+na\s+orelha)\b',normalized(p))]
        return title+'\n'+' '.join(tags),clean(' '.join(witnesses))[:260]
    for part in re.split(r'(?<=[.!?])\s+|\n+',evidence):
        part=clean(part)
        if 12<=len(part)<=44 and 3<=len(words(part))<=9 and len(set(meaningful(part)))>=3 and not repetitive(part) and part.endswith(('!','?','.')):
            if re.search(r'\b(?:musica|aplausos|risos)\b',normalized(part)):continue
            topic=contextual_prompt(part)
            if not topic:continue
            title=part.rstrip('.')
            tags=['#'+re.sub(r'[^\w]','',name)] if name else []
            if topic:tags.append(topic[1])
            tags.extend(['#Clipes','#Lives'])
            return title[0].upper()+title[1:]+'\n'+' '.join(tags),part
    topic=contextual_prompt(evidence)
    if topic:
        return fallback_caption(name,evidence),evidence[:260]
    return None

def fallback_caption(name,evidence=''):
    # Neutral prompts only: no claim of an outcome or invented game.
    norm=normalized(clean(evidence))
    tags=[]
    tag=re.sub(r'[^\w]','',clean(name))[:40]
    if tag:tags.append('#'+tag)
    prompt=contextual_prompt(evidence)
    if prompt:
        title,topic=prompt
        tags.append(topic)
    else:
        title='Momento da live'+(' de '+clean(name)[:35] if name else '')
    tags.extend(['#Clipes','#Lives'])
    return title+'\n'+' '.join(tags)

# User-supplied editorial profile, not automatic recognition of a game.
STREAMER_PROFILES={'gabepeixe':{'organization':'#loud','current_game':'#gta6'}}
OTHER_GAME=re.compile(r'\b(?:gta\s*(?:5|v|iv|4)|grand\s+theft\s+auto\s*(?:5|v|iv|4)|minecraft|valorant|fortnite|roblox|counter[\s-]*strike|cs2|free\s*fire|league\s+of\s+legends|red\s+dead|warzone|fifa|ea\s+fc)\b')
def ensure_streamer_hashtag(caption,name):
    # Name comes from the verified source, never a guessed video title.
    if not isinstance(caption,str) or not caption.strip():return caption
    if normalized(clean(name or '')) in ('origem','origem nao identificada','clipe','streamer','desconhecido'):return caption
    tag=re.sub(r'[^\w]','',clean(name or ''))[:40]
    if not tag:return caption
    proposed='#'+tag
    if any(x.casefold()==proposed.casefold() for x in re.findall(r'#[\w]+',caption)):return caption
    lines=caption.rstrip().splitlines()
    other=[]
    if lines and re.fullmatch(r'(?:#[\w]+\s*)+',lines[-1]):other=lines.pop().split()
    return '\n'.join(lines+[' '.join([proposed]+other[:4])])


def profile_caption(caption,name,evidence=''):
    key=normalized(clean(name)).lstrip('@')
    profile=STREAMER_PROFILES.get(key)
    if not profile or not caption.strip():return caption
    lines=caption.strip().splitlines()
    tags=[]
    if lines and re.fullmatch(r'(?:#[\w]+\s*)+',lines[-1]):
        tags=lines.pop().split()
    # A different named game suppresses the configured game suggestion.
    norm=normalized(clean(evidence+' '+caption))
    game='' if OTHER_GAME.search(norm) else profile['current_game']
    preferred=['#'+key,profile['organization']]
    if game:preferred.append(game)
    result=[]
    seen=set()
    for tag in preferred+tags+['#Clipes','#Lives']:
        k=tag.casefold()
        if not game and k=='#gta6':continue
        if game and k=='#gta':continue
        if k not in seen:
            seen.add(k);result.append(tag)
    return '\n'.join(lines+[' '.join(result[:5])])

def delete_local(ident, propagate=True):
    """Delete local media and hide the publication; never call remote APIs."""
    q=Queue()
    try:
        with (q.home/'submit.lock').open('a') as lock:
            try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:raise ValueError('Publicador ocupado. Tente novamente após o envio.')
            init_submissions(q.db)
            sub=q.db.execute('SELECT state FROM zernio_submissions WHERE clip_id=?',(ident,)).fetchone()
            if sub and sub['state'] in ('HOLD','SUBMITTED'):
                raise ValueError('Envio ainda não confirmado. Aguarde ou confira o Zernio antes de excluir.')
            from publisher_local.hybrid_sync import HybridOutbox
            outbox=HybridOutbox(q.home/'queue.sqlite3')
            try:
                delete_event=outbox.tombstone(ident,local_only=not propagate)
                remote_row=outbox.db.execute("SELECT state FROM hybrid_events WHERE event_id=? AND action='DELETE'",(delete_event,)).fetchone()
                remote_delete_state=remote_row['state'] if remote_row else 'PENDING'
            finally:outbox.close()
            local=q.db.execute('SELECT * FROM clips WHERE id=?',(ident,)).fetchone()
            gallery_removed=None
            with contextlib.closing(sqlite3.connect((q.source/'next.sqlite3').resolve().as_uri()+'?mode=rw',uri=True,timeout=8)) as src:
                src.row_factory=sqlite3.Row
                from publisher_local.export_registry import ensure_schema,mark_deleted,remove_export
                ensure_schema(src)
                with src:
                    src.execute('BEGIN IMMEDIATE')
                    source=src.execute('SELECT id,filename FROM clips WHERE id=?',(ident,)).fetchone()
                    row=source or local
                    if row:
                        name=row['filename']
                        if Path(name).name!=name or not name.lower().endswith('.mp4'):
                            raise ValueError('Nome de arquivo inválido.')
                        file=(q.source/'clips').resolve()/name
                        if file.is_symlink():raise ValueError('Arquivo simbólico não permitido.')
                        if src.execute('SELECT 1 FROM clips WHERE filename=? AND id<>?',(name,ident)).fetchone():
                            raise ValueError('Arquivo usado por outro clipe.')
                        if file.exists():
                            p=clip_path(q.source,name)
                            if not source and (not local or digest(p)!=local['digest']):
                                raise ValueError('Arquivo não corresponde ao registro.')
                            p.unlink()
                    mark_deleted(src,ident)
                    gallery=Path(os.environ.get('CORTALIVE_EXPORT_DIR',str(Path.home()/'storage'/'movies'/'CortaLive')))
                    gallery_removed=remove_export(src,ident,gallery)
                    src.execute('DELETE FROM clips WHERE id=?',(ident,))
            # Keep a small tombstone and attempted_at for deduplication / hourly limits.
            # Never erase remote IDs or reset publication history to an eligible state.
            with q.db:
                q.db.execute("UPDATE clips SET state='DELETED',caption='',note='' WHERE id=?",(ident,))
                q.db.execute("UPDATE zernio_submissions SET state='CANCELLED',payload=NULL,note='Excluído localmente' WHERE clip_id=? AND state='QUEUED'",(ident,))
                q.db.execute("UPDATE zernio_submissions SET payload=NULL WHERE clip_id=?",(ident,))
                has_gemini=q.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='gemini_work'").fetchone()
                if has_gemini:
                    q.db.execute("UPDATE gemini_work SET state='CLEANUP',error_code='CLIP_DELETED',result_json='' WHERE clip_id=? AND remote_name<>''",(ident,))
                    q.db.execute("DELETE FROM gemini_work WHERE clip_id=? AND remote_name=''",(ident,))
                for table in ('publication_transcripts','context_work','writer_drafts','context_progress','context_blocks','context_visual','audio_refinement','visual_revision2'):
                    if q.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone():
                        q.db.execute('DELETE FROM '+table+' WHERE clip_id=?',(ident,))
            if not propagate:
                outbox=HybridOutbox(q.home/'queue.sqlite3')
                try:outbox.complete_delete(delete_event)
                finally:outbox.close()
                remote_delete_state='DONE'
            return {'ok':True,'local_only':True,'local_delete_state':'DONE','remote_delete_state':remote_delete_state,'managed_gallery_copy_removed':gallery_removed}
    finally:q.db.close()

def audio_completion(work_state,transcript):
    # A title alone is not evidence of completed audio processing.
    if work_state in ('RUNNING','DEFERRED','RETRY','FAILED','PENDING'):
        return False
    return work_state in ('DONE','MANUAL') or bool(clean(transcript))

def gemini_caption(result,score,duration,capture_accepted=False):
    from publisher_local.gemini_api import usable_for_review
    if not usable_for_review(result,duration,score,capture_accepted):return ''
    title=result['titles'][result['best_title_index']]
    return title+'\n'+result['caption']+'\n'+' '.join(result['hashtags'])

def audio_ready(q,ident,sha):
    work=None
    transcript=''
    clip=q.db.execute('SELECT score,duration,capture_accepted FROM clips WHERE id=? AND digest=?',(ident,sha)).fetchone()
    if not clip:return False
    if q.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='context_work'").fetchone():
        row=q.db.execute('SELECT state FROM context_work WHERE clip_id=? AND digest=?',(ident,sha)).fetchone()
        if row:work=row['state']
    if q.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='publication_transcripts'").fetchone():
        row=q.db.execute('SELECT text FROM publication_transcripts WHERE clip_id=? AND digest=?',(ident,sha)).fetchone()
        if row:transcript=row['text']
    if audio_completion(work,transcript):return True
    if not q.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='gemini_work'").fetchone():return False
    row=q.db.execute("SELECT result_json FROM gemini_work WHERE clip_id=? AND digest=? AND version='gemini-video-v1' AND state='DONE'",(ident,sha)).fetchone()
    if not row:return False
    try:result=json.loads(row['result_json'])
    except (TypeError,ValueError):return False
    return bool(gemini_caption(result,clip['score'],clip['duration'],clip['capture_accepted']==1))

def audio_progress(ready,state,progress):
    if ready:return 100
    if state not in ('RUNNING','DEFERRED','RETRY') or not progress:return 0
    done,total=progress['done_frames'],progress['total_frames']
    if total<=0:return 0
    # 100% is reserved for a completed, schedulable analysis.
    return max(0,min(99,100*done//total))

def validated_writer_title(db, ident, text):
    """Only use a saved draft bound to the current media digest and audio."""
    if not text or not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='writer_drafts'").fetchone():
        return None
    row=db.execute("SELECT w.draft,c.digest FROM writer_drafts w JOIN clips c ON c.id=w.clip_id AND c.digest=w.digest WHERE c.id=?",(ident,)).fetchone()
    if not row:return None
    try:
        from publisher_local.local_writer import validate
        from publisher_local.refine_audio import writer_text
        return validate(row[0],clean(writer_text(db,ident,row[1],text))[:4800])['titulo']
    except (ValueError,ImportError,RuntimeError,TypeError):
        return None

def caption_title(caption):
    if not isinstance(caption,str):return ''
    line=caption.splitlines()[0] if caption.splitlines() else ''
    return clean(line.split(' #',1)[0])[:160] if not line.lstrip().startswith('#') else ''

def gallery_titles(data,clips):
    """Read local context only; never change original titles, approvals or queue."""
    from publisher_local.metadata import generic
    if data.resolve()!=SOURCE.resolve() or not (HOME/'queue.sqlite3').is_file():return {}
    result={}
    with contextlib.closing(sqlite3.connect((HOME/'queue.sqlite3').resolve().as_uri()+'?mode=ro',uri=True,timeout=1)) as db:
        db.row_factory=sqlite3.Row
        tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if 'clips' not in tables:return {}
        for clip in clips:
            ident=clip['id'];name=clip.get('source_name') or ''
            if clip.get('series_title') or not generic(clip.get('title'),name):continue
            q=db.execute("SELECT * FROM clips WHERE id=? AND state<>'DELETED'",(ident,)).fetchone()
            if not q:continue
            title=''
            if 'zernio_submissions' in tables:
                submission=db.execute('SELECT payload FROM zernio_submissions WHERE clip_id=?',(ident,)).fetchone()
                if submission and submission['payload']:
                    try:title=caption_title(json.loads(submission['payload']).get('caption'))
                    except (ValueError,TypeError,AttributeError):pass
            if not title and 'gemini_work' in tables:
                hybrid=db.execute("SELECT result_json FROM gemini_work WHERE clip_id=? AND digest=? AND state='DONE' ORDER BY updated DESC LIMIT 1",(ident,q['digest'])).fetchone()
                if hybrid and hybrid['result_json']:
                    try:
                        result=json.loads(hybrid['result_json'])
                        title=caption_title(gemini_caption(result,q['score'],q['duration'],dict(q).get('capture_accepted')==1))
                    except (ValueError,TypeError,KeyError):title=''
            if not title:
                text=clip.get('transcript') or ''
                if 'publication_transcripts' in tables:
                    cached=db.execute('SELECT text FROM publication_transcripts WHERE clip_id=? AND digest=?',(ident,q['digest'])).fetchone()
                    if cached and cached['text']:text=cached['text']
                title=validated_writer_title(db,ident,text) or ''
                if not title:
                    from publisher_local.refine_audio import writer_text
                    text=writer_text(db,ident,q['digest'],text)
                    try:title=conservative_caption(name,text)['titulo']
                    except ValueError:pass
                if 'context_visual' in tables:
                    visual=db.execute("SELECT title,tag FROM context_visual WHERE clip_id=? AND digest=? AND state='DONE' AND title<>''",(ident,q['digest'])).fetchone()
                    if visual and (not title or visual['tag']=='#Encontro'):title=visual['title']
                if not title:
                    short=short_context_caption(name,text)
                    if short:title=caption_title(short[0])
            if title and not generic(title,name):result[ident]=title
    return result

def init_sequence_links(db):
    db.execute("""CREATE TABLE IF NOT EXISTS gemini_sequence_links(
      source_id TEXT NOT NULL,candidate_id TEXT NOT NULL,source_digest TEXT NOT NULL,candidate_digest TEXT NOT NULL DEFAULT '',
      provenance TEXT NOT NULL,evidence TEXT NOT NULL,confidence REAL NOT NULL,
      accepted_at REAL NOT NULL,PRIMARY KEY(source_id,candidate_id))""")
    columns={r[1] for r in db.execute('PRAGMA table_info(gemini_sequence_links)')}
    if 'candidate_digest' not in columns:db.execute("ALTER TABLE gemini_sequence_links ADD COLUMN candidate_digest TEXT NOT NULL DEFAULT ''")
    db.commit()

def accepted_sequence_links():
    db_path=HOME/'queue.sqlite3'
    if not db_path.is_file():return []
    try:
        with contextlib.closing(sqlite3.connect(db_path.resolve().as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
            db.row_factory=sqlite3.Row
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='gemini_sequence_links'").fetchone():return []
            rows=db.execute("""SELECT l.source_id,l.candidate_id,l.source_digest,l.candidate_digest,
                l.provenance,l.evidence,l.confidence FROM gemini_sequence_links l
                JOIN clips c ON c.id=l.source_id AND c.digest=l.source_digest AND c.state<>'DELETED'
                ORDER BY l.accepted_at""").fetchall()
            verified=[]
            with contextlib.closing(connect_source(SOURCE)) as source:
                for item in rows:
                    original=source.execute('SELECT filename FROM clips WHERE id=?',(item['source_id'],)).fetchone()
                    candidate=source.execute('SELECT filename FROM clips WHERE id=?',(item['candidate_id'],)).fetchone()
                    if not original or not candidate:continue
                    try:
                        original_digest=digest(clip_path(SOURCE,original['filename']))
                        candidate_digest=digest(clip_path(SOURCE,candidate['filename']))
                    except (OSError,ValueError):continue
                    if original_digest!=item['source_digest'] or candidate_digest!=item['candidate_digest']:continue
                    verified.append(dict(item,accepted=True))
            return verified
    except (OSError,sqlite3.Error):return []

def accept_sequence(ident,payload):
    if not isinstance(payload,dict) or payload.get('accept') is not True:
        raise ValueError('Confirme manualmente o vínculo sugerido.')
    candidate_id=payload.get('candidate_id')
    if not isinstance(candidate_id,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',candidate_id) or candidate_id==ident:
        raise ValueError('Clipe de sequência inválido.')
    q=Queue()
    try:
        init_sequence_links(q.db)
        clip=q.db.execute("SELECT * FROM clips WHERE id=? AND state IN ('REVIEW','READY')",(ident,)).fetchone()
        if not clip:raise ValueError('Clipe não está disponível para revisão.')
        result_row=q.db.execute("SELECT result_json FROM gemini_work WHERE clip_id=? AND digest=? AND version='gemini-video-v1' AND state='DONE'",(ident,clip['digest'])).fetchone()
        if not result_row:raise ValueError('Sugestão Gemini indisponível.')
        try:result=json.loads(result_row['result_json'])
        except (ValueError,TypeError):raise ValueError('Sugestão Gemini inválida.')
        if not isinstance(result,dict):raise ValueError('Sugestão Gemini inválida.')
        if candidate_id not in result.get('continuity_candidate_ids',[]) or type(result.get('continuity_confidence')) not in (int,float) or result['continuity_confidence']<0.70:
            raise ValueError('O vínculo não tem confiança suficiente.')
        from publisher_local.gemini_worker import _sequence_candidates
        candidates={item['id']:item for item in _sequence_candidates(q,clip)}
        candidate=candidates.get(candidate_id)
        if not candidate:raise ValueError('Evidência contextual ou cronologia mudou; revise novamente.')
        source_file=clip_path(q.source,clip['filename'])
        if digest(source_file)!=clip['digest']:raise ValueError('Clipe principal foi alterado.')
        with contextlib.closing(connect_source(q.source)) as source:
            target=source.execute('SELECT filename FROM clips WHERE id=?',(candidate_id,)).fetchone()
        if not target:raise ValueError('Clipe candidato foi removido.')
        target_digest=digest(clip_path(q.source,target['filename']))
        reason=str(result.get('continuity_reason') or '').strip()[:500]
        excerpt=json.dumps({'reason':reason,'source_evidence':result.get('evidence',[]),
                            'source_digest':clip['digest'],'candidate_id':candidate_id},ensure_ascii=False,separators=(',',':'))
        with q.db:
            q.db.execute("INSERT OR REPLACE INTO gemini_sequence_links(source_id,candidate_id,source_digest,candidate_digest,provenance,evidence,confidence,accepted_at) VALUES(?,?,?,?,?,?,?,?)",
                (ident,candidate_id,clip['digest'],target_digest,'gemini-video-v1:human-accepted',excerpt,
                 float(result['continuity_confidence']),time.time()))
        return {'accepted':True,'source_id':ident,'candidate_id':candidate_id}
    finally:q.db.close()

from publisher_local import editorial_policy as editorial

def apply_editorial_preview(row,grade,current_title):
    if row.get('state') not in ('REVIEW','READY') or row.get('context')=='gemini':return
    from publisher_local.editorial_policy import reviewed_metadata
    m=reviewed_metadata(grade,row.get('review_digest'),row.get('source_name'),current_title)
    if m:
        row.update(caption=m['caption'],context='editorial_metadata',caption_preview_only=not row.get('publication_eligible',False))


def listing():
    q=Queue()
    try:
        init_submissions(q.db)
        rows=q.db.execute("""SELECT c.id,c.score,c.duration,c.capture_accepted,c.caption,c.source_name,c.source_platform,c.digest AS review_digest,c.created,
          coalesce(s.state,c.state) AS state,s.note,s.post_url,s.payload
          FROM clips c LEFT JOIN zernio_submissions s ON c.id=s.clip_id AND c.digest=s.digest
          WHERE c.state<>'DELETED' OR s.state='PUBLISHED' ORDER BY c.created ASC,c.id ASC""").fetchall()
        # Reconcile older deletions made before the synchronized endpoint.
        # A failed source read is an error, not evidence of deleted clips.
        with contextlib.closing(connect_source(q.source)) as source:
            source_columns={x[1] for x in source.execute('PRAGMA table_info(clips)')}
            source_ids={r['id'] for r in source.execute('SELECT id FROM clips')}
            live_ids={r['id']:str(r['job_id'] or '') for r in source.execute('SELECT id,job_id FROM clips')} if 'job_id' in source_columns else {}
            source_scores={r['id']:r['score'] for r in source.execute('SELECT id,score FROM clips')}
            source_titles={r['id']:r['title'] for r in source.execute('SELECT id,title FROM clips')}
            from core.clip_series import read_history,title_map,caption_for_series
            init_sequence_links(q.db)
            series_titles=title_map(read_history(source,accepted_sequence_links()))
        hybrid_ids=set()
        if (q.source/'hybrid.sqlite3').is_file():
            try:
                with contextlib.closing(sqlite3.connect((q.source/'hybrid.sqlite3').resolve().as_uri()+'?mode=ro',uri=True,timeout=2)) as hybrid:
                    hybrid_ids={r[0] for r in hybrid.execute("SELECT clip_id FROM hybrid_candidates WHERE state<>'DELETED'")}
            except sqlite3.Error:hybrid_ids=set()
        visible=[dict(r) for r in rows if r['id'] not in hybrid_ids and (r['id'] in source_ids or r['state'] in ('PUBLISHED','SUBMITTED','HOLD','DRAFT'))]
        grades=editorial.details(q)
        minimum_score=editorial.minimum(q)
        for row in visible:
            row['local_available']=row['id'] in source_ids
            row['publication_confirmed']=row['state']=='PUBLISHED'
            live=live_ids.get(row['id'],'')
            row['live_id']=live if re.fullmatch(r'[A-Za-z0-9_-]{1,160}',live) else ''
            row['publication_eligible']=score_publishable(row.get('score')) and score_publishable(source_scores.get(row['id']))
            if editorial.required(q):
                grade=grades.get(row['id'],{})
                valid=grade.get('editorial_digest')==row['review_digest'] and grade.get('editorial_version')==editorial.VERSION
                row['editorial_state']=grade.get('editorial_state','PENDING') if valid else 'PENDING'
                row['publication_score']=grade.get('editorial_score') if valid else None
                row['editorial_reason']=grade.get('editorial_reason','') if valid else ''
                row['editorial_activity']=grade.get('editorial_activity') if valid else None
                row['publication_min_score']=minimum_score
                row['publication_eligible']=valid and row['editorial_state']=='REVIEWED' and editorial.meets_minimum(row['publication_score'],minimum_score)
            raw=row.pop('payload',None)
            try:payload=json.loads(raw or '{}')
            except (ValueError,TypeError):payload={}
            if not isinstance(payload,dict):payload={}
            settings=payload.get('settings')
            row['delivery_mode']='draft' if row['state']=='DRAFT' or isinstance(settings,dict) and settings.get('draft') is True else 'direct'
            if row['state'] not in ('REVIEW','READY') and isinstance(payload.get('caption'),str):
                row['caption']=payload['caption']
        counts={}
        for row in visible:counts[row['state']]=counts.get(row['state'],0)+1
        # Separate caps: published history cannot crowd out the active queue.
        clips=[r for r in visible if r['state'] not in ('PUBLISHED','DRAFT')][:100]+[r for r in reversed(visible) if r['state'] in ('PUBLISHED','DRAFT')][:100]
        pending=[r['id'] for r in clips if r['state'] in ('REVIEW','READY')]
        try:contexts=context_map(q,pending)
        except Exception:contexts={}
        # Only matching cached audio from this video may provide a contextual suggestion.
        cached={}
        if pending and q.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='publication_transcripts'").fetchone():
            cached={r['clip_id']:r['text'] for r in q.db.execute("""
                SELECT t.clip_id,t.text FROM publication_transcripts t
                JOIN clips c ON c.id=t.clip_id AND c.digest=t.digest
            """)}
        from publisher_local.refine_audio import writer_text
        refined={}
        if cached:
            for item in q.db.execute("SELECT id,digest FROM clips"):
                ident=item['id']
                if ident in cached:refined[ident]=writer_text(q.db,ident,item['digest'],cached[ident])
        visual={}
        if pending and q.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='context_visual'").fetchone():
            visual={v['clip_id']:dict(v) for v in q.db.execute("SELECT v.* FROM context_visual v JOIN clips c ON c.id=v.clip_id AND c.digest=v.digest WHERE v.state='DONE' AND v.title<>''")}
        service=context_service_state(q)
        try:
            busy=audio_render_busy(q.source)
        except sqlite3.Error:busy=None
        progress={}
        if pending and q.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='context_progress'").fetchone():
            progress={r['clip_id']:dict(r) for r in q.db.execute('SELECT p.* FROM context_progress p JOIN clips c ON c.id=p.clip_id AND c.digest=p.digest')}
        work={}
        if pending and q.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='context_work'").fetchone():
            work={r['clip_id']:r['state'] for r in q.db.execute("""
                SELECT w.clip_id,w.state FROM context_work w
                JOIN clips c ON c.id=w.clip_id AND c.digest=w.digest
            """)}
        gemini_results={}
        gemini_events={}
        if q.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='gemini_work'").fetchone():
            from publisher_local.gemini_worker import MAX_ATTEMPTS, RETRYABLE_FAILURES, error_message
            from publisher_local.gemini_api import MODEL_ALLOWLIST
            for item in q.db.execute("SELECT w.clip_id,w.state,w.result_json,w.error_code,w.attempts,w.retry_at FROM gemini_work w JOIN clips c ON c.id=w.clip_id AND c.digest=w.digest WHERE w.version='gemini-video-v1' AND c.state IN ('REVIEW','READY') AND NOT EXISTS(SELECT 1 FROM zernio_submissions s WHERE s.clip_id=c.id OR s.digest=c.digest)"):
                try: result=json.loads(item['result_json']) if item['result_json'] else None
                except (ValueError,TypeError): result=None
                can_retry=(item['state']=='FAILED' and result is None and item['attempts']<MAX_ATTEMPTS and (item['error_code'] in RETRYABLE_FAILURES or legacy_gemini_retry(q.db,item['clip_id'],item['error_code'])))
                gemini_results[item['clip_id']]={'state':item['state'],'result':result,'error':item['error_code'],
                    'message':error_message(item['error_code']),'attempts':item['attempts'],'retry_at':item['retry_at'],'can_retry':can_retry}
            if q.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='gemini_events'").fetchone():
                for item in q.db.execute("SELECT e.* FROM gemini_events e JOIN clips c ON c.id=e.clip_id AND c.digest=e.digest WHERE e.version='gemini-video-v1' AND c.state IN ('REVIEW','READY') AND NOT EXISTS(SELECT 1 FROM zernio_submissions s WHERE s.clip_id=c.id OR s.digest=c.digest) ORDER BY e.id"):
                    metrics=gemini_events.setdefault(item['clip_id'],{'stages':{},'model':None,'stage':'PENDING','elapsed':0})
                    stage=item['stage'] if item['stage'] in ('UPLOAD','FILE_PROCESSING','GENERATION','CLEANUP') else 'OTHER'
                    duration=max(0,int(item['duration_ms'] or 0))
                    if item['state']=='RUNNING':
                        try:duration=max(duration,max(0,int((time.time()-float(item['started_at']))*1000)))
                        except (TypeError,ValueError,OverflowError):pass
                    agg=metrics['stages'].setdefault(stage,{'attempts':0,'duration_ms':0,'state':item['state']})
                    agg['attempts']+=1
                    agg['duration_ms']+=duration
                    agg['state']=item['state']
                    metrics['elapsed']+=duration
                    if item['model'] in MODEL_ALLOWLIST:metrics['model']=item['model']
                    metrics['stage']=stage
        hybrid_states={}
        from publisher_local.hybrid_client import load_config
        hybrid_config=load_config(q.home)
        if hybrid_config.get('enabled') is True and hybrid_config.get('media_consent') is True:
            try:hybrid_states={item[0]:item[1] for item in q.db.execute("SELECT h.clip_id,e.state FROM hybrid_current h JOIN hybrid_events e ON e.event_id=h.event_id WHERE e.action='ANALYZE'")}
            except sqlite3.Error:pass
        for r in clips:
            if r['id'] in gemini_results:r['gemini_analysis']=gemini_results[r['id']]
            ga=gemini_results.get(r['id'])
            if ga and ga.get('state')=='DONE' and isinstance(ga.get('result'),dict):
                try:
                    from publisher_local.gemini_worker import _sequence_candidates
                    candidates={item['id']:item for item in _sequence_candidates(q,r)}
                    result=ga['result']
                    if type(result.get('continuity_confidence')) in (int,float) and result['continuity_confidence']>=0.70:
                        r['continuity_suggestions']=[{'id':ident,'title':candidates[ident].get('title','')}
                            for ident in result.get('continuity_candidate_ids',[]) if ident in candidates]
                except (OSError,sqlite3.Error,TypeError,ValueError):pass
            if r['id'] not in pending:continue
            r.update(contexts.get(r['id'],{'context':'missing','excerpt':'','caption':''}))
            if r['id'] in cached:
                try:
                    suggestion=conservative_caption(r['source_name'],refined.get(r['id'],cached[r['id']]))
                except ValueError:
                    pass
                else:
                    r.update(context='conservative',excerpt=suggestion['evidencia'],
                        caption=suggestion['titulo']+'\n'+suggestion['hashtags'])
            if r['context']=='transcript':
                concise_transcript(r,cached.get(r['id'],''))
            if r['context'] in ('missing','transcript_only') and r['id'] in cached:
                short=short_context_caption(r['source_name'],cached[r['id']])
                if short:r.update(context='short_speech',caption=short[0],excerpt=short[1])
            v=visual.get(r['id'])
            if v and (r['context']!='conservative' or v['tag']=='#Encontro'):
                r.update(context='visual',caption=v['title']+'\n'+v['tag']+' #Clipes #Lives',excerpt=v['evidence'])
            state=work.get(r['id'])
            ga=gemini_results.get(r['id'])
            gemini_ok=bool(ga and ga.get('state')=='DONE' and gemini_caption(ga.get('result'),r['score'],r['duration'],r['capture_accepted']==1))
            r['gemini_ready']=gemini_ok
            r['audio_transcript_ready']=bool(clean(cached.get(r['id'],'')))
            r['gemini_review_required']=bool(ga and ga.get('state')=='DONE' and not gemini_ok)
            r['audio_ready']=audio_completion(state,cached.get(r['id'],'')) or gemini_ok
            r['review_ready']=r['audio_ready']
            telemetry=gemini_events.get(r['id'],{'stages':{},'model':None,'stage':'PENDING','elapsed':0})
            r['gemini_model']=telemetry['model']
            r['gemini_stage']='COMPLETE' if ga and ga.get('state')=='DONE' and gemini_ok else telemetry['stage']
            r['gemini_elapsed']=telemetry['elapsed']
            r['gemini_metrics']=telemetry['stages']
            r['gemini_error']=ga.get('message') if ga and ga.get('error') and ga.get('state') in ('FAILED','RETRY_WAIT','CLEANUP') else ''
            if r['audio_ready']:
                state='READY' if (gemini_ok or r['context'] in ('conservative','short_speech','visual','gemini')) else 'MANUAL'
            elif state=='RUNNING' and service!='ACTIVE':state='DEFERRED'
            r['analysis_state']=state or 'PENDING'
            p=progress.get(r['id'])
            r['analysis_percent']=audio_progress(r['audio_ready'],r['analysis_state'],p)
            if r['audio_ready']:phase='COMPLETE'
            elif r['analysis_state']=='FAILED':phase='FAILED'
            elif service!='ACTIVE':phase=service
            elif busy and r['analysis_state']!='RUNNING':phase='WAITING_ENGINE'
            elif r['analysis_state']=='RUNNING':phase=p['phase'] if p else 'STARTING'
            else:phase=r['analysis_state']
            if not r['audio_ready'] and hybrid_states.get(r['id']) in ('PENDING','RETRY','IN_FLIGHT','SENT'):phase='REMOTE_ANALYSIS'
            elif not r['audio_ready'] and hybrid_states.get(r['id'])=='DONE' and r['gemini_review_required']:phase='REMOTE_REVIEW'
            r['analysis_phase']=phase
            if r['context'] in ('missing','transcript_only'):
                r['fallback_caption']=fallback_caption(r['source_name'],cached.get(r['id'],'')+' '+r.get('excerpt',''))
            evidence=clean(cached.get(r['id'],''))+' '+clean(r.get('excerpt',''))
            if r.get('caption'):
                r['caption']=profile_caption(r['caption'],r['source_name'],evidence)
            if r.get('fallback_caption'):
                r['fallback_caption']=profile_caption(r['fallback_caption'],r['source_name'],evidence)
            if r.get('audio_ready'):
                ai_title=validated_writer_title(q.db,r['id'],cached.get(r['id'],''))
                if ai_title and not (v and v['tag']=='#Encontro'):
                    from core.clip_series import caption_for_series
                    r['caption']=caption_for_series(ai_title,r.get('caption') or r.get('fallback_caption') or fallback_caption(r['source_name']))
                    r['context']='local_ai'
            if ga and ga.get('state')=='DONE' and r['context'] not in ('conservative','short_speech','visual'):
                automatic=gemini_caption(ga.get('result'),r['score'],r['duration'],r['capture_accepted']==1)
                if automatic:
                    r.update(context='gemini',caption=automatic,excerpt=ga['result'].get('summary',''))
            apply_editorial_preview(r,grades.get(r['id'],{}),source_titles.get(r['id']))
            if r['id'] in series_titles:
                title=series_titles[r['id']]
                r['series_title']=title
                r['caption']=caption_for_series(title,r.get('caption') or r.get('fallback_caption'))
                if r.get('fallback_caption'):
                    r['fallback_caption']=caption_for_series(title,r['fallback_caption'])
            for field in ('caption','fallback_caption'):
                if r.get(field):r[field]=ensure_streamer_hashtag(r[field],r.get('source_name',''))
        from publisher_local.audience_sync import read_report
        for r in clips:
            if r.get('local_available'):
                r['virtual_audience']=read_report(q.home,r['id'],r.get('review_digest'),r.get('duration'))
        eligible_counts=dict(counts)
        for kind in ('REVIEW','READY'):
            eligible_counts[kind]=sum(r['state']==kind and r['publication_eligible'] for r in visible)
        return {'clips':clips,'counts':counts,'eligible_counts':eligible_counts,'paused':(HOME/'pause').exists(),'context_service':service,'minimum_score':minimum_score,'editable_minimum_score':editorial.required(q)}
    finally:q.db.close()

def options():
    account,info=creator(get_key())
    limits=info.get('postingLimits',{})
    return {'account':str(account),'username':'clipesd.s.s',
        'can_post':info.get('creator',{}).get('canPostMore') is True,
        'privacy':[x['value'] for x in info.get('privacyLevels',[]) if isinstance(x,dict) and x.get('value')],
        'public_only_direct':info.get('public_only_direct') is True,
        'duration_max':limits.get('maxVideoDurationSec'),
        'interactions':{k:limits.get('interactionSettings',{}).get(k,{}).get('enabled') is True
                        for k in ('allow_comment','allow_duet','allow_stitch')},
        'noncommercial':any(x.get('value')=='none' for x in info.get('commercialContentTypes',[]) if isinstance(x,dict))}

def enqueue(ident,b):
    if any(b.get(k) is not True for k in ('reviewed','rights','consent','noncommercial','music_confirmed')):
        raise ValueError('Revise o vídeo, direitos, termos musicais e confirme o envio.')
    caption=b.get('caption')
    if not isinstance(caption,str) or not caption.strip() or len(caption)>2200:
        raise ValueError('Legenda inválida.')
    if not isinstance(b.get('privacy'),str):raise ValueError('Selecione a privacidade.')
    opts=options()
    if not opts['can_post'] or not opts['noncommercial'] or b['privacy'] not in opts['privacy']:
        raise ValueError('Permissões mudaram. Reabra a revisão.')
    if b.get('account')!=opts['account']:raise ValueError('Conta mudou. Reabra a revisão.')
    mode=b.get('delivery_mode','direct')
    if mode not in ('direct','draft'):raise ValueError('Modo de envio inválido.')
    if b.get('public_only_direct') is True and (mode!='direct' or not opts.get('public_only_direct') or b['privacy']!='PUBLIC_TO_EVERYONE'):
        raise ValueError('A publicação pública exclusiva mudou. Reabra a revisão.')
    settings={'privacy_level':b['privacy']}
    if mode=='draft':settings['draft']=True
    for k,v in opts['interactions'].items():
        if type(b.get(k)) is not bool or (b[k] and not v):raise ValueError('Interações inválidas.')
        settings[k]=b[k]
    with (HOME/'submit.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        q=Queue()
        try:
            init_submissions(q.db)
            with contextlib.closing(connect_source(q.source)) as source:
                columns={x[1] for x in source.execute('PRAGMA table_info(clips)')}
                current_score=source.execute('SELECT score FROM clips WHERE id=?',(ident,)).fetchone()
                if not current_score or (not editorial.required(q) and not score_publishable(current_score['score'])):raise ValueError('Somente cortes acima de 85 pontos podem ser publicados.')
                if 'source_platform' in columns and source.execute("SELECT 1 FROM clips WHERE id=? AND source_platform='hybrid'",(ident,)).fetchone():
                    raise ValueError('Candidato híbrido é analisado pela VPS e não pode ser publicado por este motor.')
            r=q.db.execute("SELECT * FROM clips WHERE id=? AND state IN ('REVIEW','READY')",(ident,)).fetchone()
            if not r:raise ValueError('Clipe não encontrado.')
            if editorial.score(q,ident,r['digest'],r['score']) is None:raise ValueError(f'Somente cortes com qualidade editorial confirmada acima de {editorial.minimum(q)} podem ser publicados.')
            if not audio_ready(q,ident,r['digest']):
                raise ValueError('Aguarde a conclusão da análise do áudio antes de agendar.')
            if q.db.execute('SELECT 1 FROM zernio_submissions WHERE clip_id=? OR digest=?',(ident,r['digest'])).fetchone():
                raise ValueError('Já existe uma tentativa registrada.')
            if r['duration']>float(opts['duration_max']):raise ValueError('Duração não permitida.')
            p=clip_path(q.source,r['filename'])
            if digest(p)!=r['digest']:raise ValueError('Arquivo alterado.')
            settings.update(content_preview_confirmed=True,express_consent_given=True)
            payload=json.dumps({'account':opts['account'],'caption':caption.strip(),'settings':settings},ensure_ascii=False)
            q.db.execute('INSERT INTO zernio_submissions(clip_id,digest,state,payload,approved_at) VALUES(?,?,?,?,?)',
                         (ident,r['digest'],'QUEUED',payload,time.time()))
            q.db.commit()
            return {'state':'QUEUED'}
        finally:q.db.close()

def enqueue_batch(b):
    """One explicit authorization for an immutable list of already-previewed clips.
    Future clips never enter this submission; all proposals are atomic, none sent here.
    """
    if not isinstance(b,dict) or any(b.get(k) is not True for k in ('reviewed','rights','consent','noncommercial','music_confirmed')):
        raise ValueError('Confira todos os vídeos, direitos e termos antes de autorizar.')
    live=b.get('live_id')
    items=b.get('items')
    if not isinstance(live,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,160}',live) or not isinstance(items,list) or not 1<=len(items)<=100:
        raise ValueError('Escolha de 1 a 100 cortes desta live.')
    if b.get('privacy')!='PUBLIC_TO_EVERYONE' or b.get('public_only_direct') is not True:
        raise ValueError('Confirme a publicação pública dos cortes selecionados.')
    seen=set()
    for item in items:
        if not isinstance(item,dict) or not isinstance(item.get('id'),str) or not re.fullmatch(r'[a-f0-9]{32}',item['id']) or item['id'] in seen:
            raise ValueError('Lista de clipes inválida ou duplicada.')
        if not isinstance(item.get('review_digest'),str) or not re.fullmatch(r'[a-f0-9]{64}',item['review_digest']):
            raise ValueError('Identidade da prévia inválida.')
        if not isinstance(item.get('caption'),str) or not item['caption'].strip() or len(item['caption'])>2200:
            raise ValueError('Confira as descrições de todos os clipes.')
        seen.add(item['id'])
    opts=options()
    if not opts.get('can_post') or not opts.get('noncommercial') or not opts.get('public_only_direct') or opts.get('privacy')!=['PUBLIC_TO_EVERYONE'] or b.get('account')!=opts.get('account'):
        raise ValueError('A conta ou a visibilidade mudou. Abra a revisão novamente.')
    settings={'privacy_level':'PUBLIC_TO_EVERYONE'}
    for k,v in opts['interactions'].items():
        if type(b.get(k)) is not bool or (b[k] and not v):raise ValueError('Interações inválidas.')
        settings[k]=b[k]
    settings.update(content_preview_confirmed=True,express_consent_given=True)
    with (HOME/'submit.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        q=Queue()
        try:
            init_submissions(q.db)
            prepared=[]
            with contextlib.closing(connect_source(q.source)) as source, q.db:
                cols={x[1] for x in source.execute('PRAGMA table_info(clips)')}
                if 'job_id' not in cols:raise ValueError('Identidade da live indisponível.')
                q.db.execute('BEGIN IMMEDIATE')
                already_queued=q.db.execute("SELECT count(*) FROM zernio_submissions WHERE state='QUEUED'").fetchone()[0]
                if already_queued+len(items)>105:raise ValueError('A fila autorizada já está cheia. Escolha menos cortes para este lote.')
                approved_at=time.time()
                approval_expires_at=approved_at+8*86400
                for item in items:
                    ident=item['id']
                    src=source.execute("SELECT filename,job_id,score"+(",source_platform" if 'source_platform' in cols else "")+" FROM clips WHERE id=?",(ident,)).fetchone()
                    if not src or src['job_id']!=live or ('source_platform' in cols and src['source_platform']=='hybrid'):
                        raise ValueError('Um corte não pertence mais à live selecionada.')
                    row=q.db.execute("SELECT * FROM clips WHERE id=? AND state IN ('REVIEW','READY')",(ident,)).fetchone()
                    if not row or row['filename']!=src['filename'] or row['digest']!=item['review_digest']:
                        raise ValueError('Um corte mudou ou não está mais disponível. Reabra a revisão.')
                    if editorial.score(q,ident,row['digest'],row['score']) is None or (not editorial.required(q) and not score_publishable(src['score'])):raise ValueError(f'O lote inclui corte não liberado pela nota mínima de {editorial.minimum(q)}. Atualize a revisão.')
                    if not audio_ready(q,ident,row['digest']):raise ValueError('Um corte ainda está em análise.')
                    if q.db.execute('SELECT 1 FROM zernio_submissions WHERE clip_id=? OR digest=?',(ident,row['digest'])).fetchone():
                        raise ValueError('Um corte já foi autorizado. Atualize o lote.')
                    if row['duration']>float(opts['duration_max']):raise ValueError('Um corte excede a duração permitida.')
                    p=clip_path(q.source,row['filename'])
                    if digest(p)!=row['digest']:raise ValueError('Um arquivo mudou após a revisão.')
                    payload=json.dumps({'account':opts['account'],'caption':item['caption'].strip(),'settings':settings,'approved_live_id':live,'approval_expires_at':approval_expires_at},ensure_ascii=False)
                    prepared.append((ident,row['digest'],'QUEUED',payload,approved_at))
                q.db.executemany('INSERT INTO zernio_submissions(clip_id,digest,state,payload,approved_at) VALUES(?,?,?,?,?)',prepared)
            return {'state':'QUEUED','queued':len(prepared)}
        finally:q.db.close()


def set_minimum_score(value):
    with (HOME/'submit.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise ValueError('Publicador ocupado; tente novamente em instantes.')
        q=Queue()
        try:return {'minimum_score':editorial.set_minimum(q,value)}
        finally:q.db.close()

def set_pause(paused):
    if paused is True:(HOME/'pause').touch()
    elif paused is False:(HOME/'pause').unlink(missing_ok=True)
    else:raise ValueError('Estado inválido.')
    return {'paused':paused}


def legacy_gemini_retry(db,ident,error_code):
    # Only an explicit retry of a recorded 2.5 request, never a blind retry of a new model's 404.
    if error_code not in ('NOT_FOUND','GENERATION_RESOURCE_NOT_FOUND','MODEL_NOT_FOUND'):return False
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='gemini_requests'").fetchone():return False
    row=db.execute('SELECT model FROM gemini_requests WHERE clip_id=? ORDER BY at DESC,rowid DESC LIMIT 1',(ident,)).fetchone()
    return bool(row and row[0]=='gemini-2.5-flash-lite')


def retry_gemini(ident):
    from publisher_local import gemini_api
    from publisher_local.gemini_worker import (MAX_ATTEMPTS, RETRYABLE_FAILURES, VERSION,
        _retry_delay, error_message, init as init_gemini)
    lock_path=HOME/'gemini-retry.lock'
    with lock_path.open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise ValueError('Outra nova tentativa está em andamento.')
        q=Queue()
        try:
            init_gemini(q);init_submissions(q.db)
            if not re.fullmatch(r'[a-f0-9]{32}',ident):raise ValueError('Clipe inválido.')
            clip=q.db.execute("SELECT * FROM clips WHERE id=? AND state IN ('REVIEW','READY')",(ident,)).fetchone()
            if not clip:raise ValueError('Clipe atual não encontrado para nova tentativa.')
            work=q.db.execute('SELECT * FROM gemini_work WHERE clip_id=? AND digest=? AND version=?',(ident,clip['digest'],VERSION)).fetchone()
            if not work or work['state']!='FAILED' or work['result_json']:
                raise ValueError('Somente falhas sem resultado podem ser tentadas novamente.')
            legacy_retry=legacy_gemini_retry(q.db,ident,work['error_code'])
            if work['error_code'] not in RETRYABLE_FAILURES and not legacy_retry:raise ValueError(error_message(work['error_code']))
            if work['attempts']>=MAX_ATTEMPTS:raise ValueError('Limite de tentativas atingido; revise o erro antes de novo envio.')
            if q.db.execute('SELECT 1 FROM zernio_submissions WHERE clip_id=? OR digest=?',(ident,clip['digest'])).fetchone():
                raise ValueError('Clipe já submetido; nova análise bloqueada.')
            try:cfg=gemini_api._read_secret(HOME)
            except gemini_api.GeminiError:raise ValueError('Chave Gemini local indisponível.')
            if cfg.get('model')=='gemini-2.5-flash-lite':raise ValueError(error_message('MODEL_LEGACY_DISABLED'))
            if cfg.get('model') not in gemini_api.MODEL_ALLOWLIST or cfg.get('source')!='ai_studio_confirmed' or any(type(cfg.get(k)) is not int or cfg[k]<1 for k in ('rpm','tpm','rpd')):
                raise ValueError('Confirme as cotas do modelo e projeto antes de tentar novamente.')
            if not (cfg.get('enabled') is True and cfg.get('free_project_confirmed') is True and cfg.get('google_media_consent') is True):
                raise ValueError('Gemini desativado ou consentimento de mídia ausente.')
            if (HOME/'context.stop').exists():raise ValueError('Análise Gemini pausada; retome o worker antes de tentar novamente.')
            try:
                with contextlib.closing(connect_source(q.source)) as source_db:
                    source_columns={r[1] for r in source_db.execute('PRAGMA table_info(clips)')}
                    source_row=source_db.execute('SELECT id'+(',filename' if 'filename' in source_columns else '')+' FROM clips WHERE id=?',(ident,)).fetchone()
            except sqlite3.Error:source_row=None
            if not source_row or ('filename' in source_columns and source_row['filename']!=clip['filename']):
                raise ValueError('Clipe de origem excluído ou alterado.')
            try:video=clip_path(q.source,clip['filename'])
            except (OSError,ValueError):raise ValueError('Arquivo local do clipe indisponível.')
            if digest(video)!=clip['digest']:raise ValueError('Digest local não confere; nova tentativa bloqueada.')
            if legacy_retry:
                try:models=gemini_api.list_models(HOME)
                except gemini_api.GeminiError:raise ValueError('Não foi possível verificar o novo modelo.')
                if not models.get('selected_model_available'):raise ValueError('O novo modelo não está disponível neste projeto.')
            remote=work['remote_name']
            if remote:
                try:files=gemini_api.list_files(HOME)
                except gemini_api.GeminiError:raise ValueError('Não foi possível reconciliar o handle remoto; tente mais tarde.')
                found=next((x for x in files if isinstance(x,dict) and x.get('name')==remote),None)
                if found:
                    expected='cortalive-'+gemini_api.instance_id(HOME)+'-'+ident+'-'+clip['digest'][:12]
                    if found.get('displayName')!=expected:raise ValueError('Handle remoto não corresponde a esta tarefa; não foi removido.')
                    try:gemini_api.delete_file(remote,HOME)
                    except gemini_api.GeminiError as exc:
                        if exc.code not in ('NOT_FOUND','REMOTE_FILE_NOT_FOUND'):raise ValueError('Não foi possível limpar o handle remoto.')
            now=time.time();delay=_retry_delay(None,max(1,work['attempts']))
            q.db.execute('UPDATE gemini_work SET state=?,remote_name=?,retry_at=?,updated=? WHERE clip_id=? AND digest=? AND version=? AND state=?',
                ('RETRY_WAIT','',now+delay,now,ident,clip['digest'],VERSION,'FAILED'))
            if q.db.execute('SELECT changes()').fetchone()[0]!=1:raise ValueError('Estado mudou durante a solicitação; recarregue a fila.')
            q.db.commit()
            return {'state':'RETRY_WAIT','retry_after_seconds':int(delay),'message':'Nova tentativa agendada com backoff; nenhuma edição do clipe foi alterada.'}
        finally:q.db.close()


def gemini_status():
    from publisher_local import gemini_api
    status = gemini_api.public_status(HOME)
    status['billing_state'] = 'user_confirmed_free' if status['free_project_confirmed'] else 'unknown'
    status['usage_policy'] = 'No tier gratuito, o conteúdo enviado pode ser usado para melhorar produtos Google.'
    try:
        from publisher_local.gemini_worker import PACIFIC, TIMEZONE_INSTALL, _today_start
        status['timezone_ready'] = PACIFIC is not None
        status['timezone_install'] = TIMEZONE_INSTALL if PACIFIC is None else None
    except Exception:
        PACIFIC=None
        _today_start=None
        status['timezone_ready'] = False
        status['timezone_install'] = 'python -m pip install tzdata'
    q = Queue()
    try:
        usage_window={'rpm_used':0,'tpm_reserved':0,'rpd_used':None,'rpd_reset_ready':PACIFIC is not None}
        usage_by_model={}
        if q.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='gemini_requests'").fetchone():
            now=time.time()
            for model in status.get('quota_by_model',{}):
                rpm,tpm=q.db.execute('SELECT COUNT(*),COALESCE(SUM(estimate),0) FROM gemini_requests WHERE model=? AND at>=?',(model,now-60)).fetchone()
                rpd=q.db.execute('SELECT COUNT(*) FROM gemini_requests WHERE model=? AND at>=?',(model,_today_start(now))).fetchone()[0] if PACIFIC is not None else None
                usage_by_model[model]={'rpm_used':rpm,'tpm_reserved':tpm,'rpd_used':rpd}
            usage_window=usage_by_model.get(status.get('model'),usage_window)
            usage_window['rpd_reset_ready']=PACIFIC is not None
        status['usage_window']=usage_window
        status['usage_by_model']=usage_by_model
        if q.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='gemini_work'").fetchone():
            status['queue'] = {r[0]: r[1] for r in q.db.execute('SELECT state,COUNT(*) FROM gemini_work GROUP BY state')}
            totals = q.db.execute('SELECT COUNT(*),COALESCE(SUM(input_tokens),0),COALESCE(SUM(output_tokens),0),COALESCE(SUM(estimated_tokens),0) FROM gemini_work').fetchone()
            status['usage'] = {'finished_or_attempted': totals[0], 'input_tokens_returned': totals[1], 'output_tokens_returned': totals[2], 'estimated_tokens_reserved': totals[3], 'source': 'Gemini usageMetadata plus local estimate'}
            status['errors'] = q.db.execute("SELECT COUNT(*) FROM gemini_work WHERE error_code<>''").fetchone()[0]
        else:
            status['queue'] = {}; status['usage'] = {'input_tokens_returned': 0, 'output_tokens_returned': 0, 'estimated_tokens_reserved': 0, 'source': 'unknown'}; status['errors'] = 0
    finally: q.db.close()
    return status


def gemini_settings(payload):
    from publisher_local import gemini_api
    return gemini_api.save_settings(payload, HOME)


def gemini_test():
    from publisher_local import gemini_api
    status = gemini_api.public_status(HOME)
    if not status['configured']:
        raise ValueError('Configure uma chave no campo protegido primeiro')
    try:
        models=gemini_api.list_models(HOME)
    except gemini_api.GeminiError as exc:
        from publisher_local.gemini_worker import error_message
        return {'ok':False,'stage':'listModels','generation_attempted':False,'generation_eligible':False,
            'error_code':exc.code,'error_reason':exc.reason,'message':error_message(exc.code)}
    eligible=bool(status.get('generation_eligible') and models.get('selected_model_available'))
    if not models.get('selected_model_available'):
        message='listModels respondeu, mas não listou o modelo selecionado para este projeto. Nenhuma geração foi feita.'
    elif eligible:
        message='listModels respondeu. Nenhuma geração nem envio de vídeo foi feito.'
    else:
        message='listModels respondeu, mas a geração permanece bloqueada até confirmar as cotas do modelo e do projeto e o consentimento.'
    return {'ok':True,'stage':'listModels','generation_attempted':False,'generation_eligible':eligible,'message':message,**models}
