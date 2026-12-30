"""Independent background queue. No publication without recorded per-video consent."""
import argparse
import contextlib
import fcntl
import json
import math
import re
import os
import time
from urllib.parse import quote,urlsplit
from publisher_local.queue_local import Queue, HOME, clip_path, digest, connect_source, score_publishable, MIN_PUBLISH_SCORE
from publisher_local.zernio_send import creator, get_key, init_submissions, request, upload

POLL=60
STATUS_POLL=300
DAY=86400
INTERVAL=1200
DAILY_LIMIT=15  # Local ceiling; creator preflight and provider quotas still apply.

def update(q,ident,state,note='',**fields):
    if not set(fields)<= {'remote_id','checked_at','post_url','attempted_at'}:raise ValueError('Campo inválido')
    fields.update(state=state,note=note)
    q.db.execute('UPDATE zernio_submissions SET '+','.join(k+'=?' for k in fields)+' WHERE clip_id=?',(*fields.values(),ident))
    q.db.commit()

def status_of(post,remote_id,expected_draft=False):
    if str(post.get('_id'))!=str(remote_id):raise ValueError('ID remoto não corresponde')
    platforms=post.get('platforms',[])
    tt=[x for x in platforms if x.get('platform')=='tiktok']
    if len(tt)!=1 or len(platforms)!=1:raise ValueError('Plataforma não confirmada')
    item=tt[0]
    specific=item.get('platformSpecificData') or {}
    state=item.get('status')
    is_draft=specific.get('isDraft') is True or post.get('isDraft') is True
    if state in ('failed','cancelled') or post.get('status') in ('failed','cancelled'):
        return 'FAILED',None
    if is_draft:
        if state=='published' and post.get('status')=='published':
            # Zernio resolves the URL only after the creator posts publicly.
            url=item.get('platformPostUrl')
            if url:
                u=urlsplit(url)
                if u.scheme=='https' and u.hostname in ('www.tiktok.com','tiktok.com') and '/video/' in u.path:
                    return 'PUBLISHED',url
                return 'HOLD',None
            return 'DRAFT',None
        return 'SUBMITTED',None
    if expected_draft and state=='published' and post.get('status')=='published':
        # A direct URL or missing draft marker is not proof of inbox delivery.
        return 'HOLD',None
    if state=='published' and post.get('status')=='published':
        url=item.get('platformPostUrl')
        if url:
            u=urlsplit(url)
            if u.scheme!='https' or u.hostname not in ('www.tiktok.com','tiktok.com'):url=None
        return 'PUBLISHED',url
    if state in ('failed','cancelled') or post.get('status') in ('failed','cancelled'):
        return 'FAILED',None
    return 'SUBMITTED',None

def sync(q,key,now=None):
    now=time.time() if now is None else now
    rows=q.db.execute("""SELECT * FROM zernio_submissions
      WHERE remote_id IS NOT NULL AND (state='SUBMITTED' OR state='DRAFT' OR (state='PUBLISHED' AND post_url IS NULL))
      AND coalesce(checked_at,0)<=? ORDER BY coalesce(checked_at,0) LIMIT 3""",(now-STATUS_POLL,)).fetchall()
    for row in rows:
        try:
            post=request(key,'/posts/'+quote(row['remote_id'],safe=''))['post']
            payload=json.loads(row['payload'] or '{}')
            expected=payload.get('settings',{}).get('draft') is True
            state,url=status_of(post,row['remote_id'],expected)
            note={'DRAFT':'Rascunho entregue; finalize pela caixa de entrada do TikTok',
                  'HOLD':'Modo de entrega não confirmado; confira o Zernio antes de repetir'}.get(state,'Status consultado no Zernio')
            update(q,row['clip_id'],state,note,checked_at=now,post_url=url)
        except Exception:
            update(q,row['clip_id'],row['state'],'Consulta pendente; nenhuma republicação',checked_at=now)

from publisher_local import editorial_policy as editorial

def process(q,key,now=None):
    now=time.time() if now is None else now
    if (q.home/'pause').exists():return
    # New instruction supersedes older authorizations for low-scoring cuts, without deleting media/history.
    if not editorial.required(q):
      with q.db:
        q.db.execute("UPDATE zernio_submissions SET state='INVALID',note='Nota de 85 pontos ou menos; excluído somente do envio' WHERE state='QUEUED' AND EXISTS (SELECT 1 FROM clips c WHERE c.id=zernio_submissions.clip_id AND coalesce(c.score,0)<=?)",(MIN_PUBLISH_SCORE,))
    count,last=q.db.execute('SELECT COUNT(*),MAX(attempted_at) FROM zernio_submissions WHERE attempted_at>=?',(now-DAY,)).fetchone()
    if count>=DAILY_LIMIT or (last and now-last<INTERVAL):return
    if q.db.execute("SELECT 1 FROM zernio_submissions WHERE state='HOLD' LIMIT 1").fetchone():return
    if editorial.required(q):
        candidates=q.db.execute("SELECT s.*,c.filename,c.duration,c.score,c.created FROM zernio_submissions s JOIN clips c ON c.id=s.clip_id WHERE s.state='QUEUED' AND c.state<>'DELETED'").fetchall()
        ranked=[]
        for candidate in candidates:
            grade=editorial.score(q,candidate['clip_id'],candidate['digest'],candidate['score'])
            if grade is not None:ranked.append((grade,candidate))
        row=max(ranked,key=lambda x:(x[0],-x[1]['created']))[1] if ranked else None
    else:
        row=q.db.execute("""SELECT s.*,c.filename,c.duration,c.score FROM zernio_submissions s JOIN clips c ON c.id=s.clip_id
          WHERE s.state='QUEUED' AND c.state<>'DELETED' AND c.score>? ORDER BY c.score DESC,c.created ASC,s.approved_at ASC,c.id ASC LIMIT 1""",(MIN_PUBLISH_SCORE,)).fetchone()
    if not row:return
    ident=row['clip_id']
    with contextlib.closing(connect_source(q.source)) as source:
        exists=source.execute('SELECT score FROM clips WHERE id=? AND filename=?',(ident,row['filename'])).fetchone()
    if not exists:
        update(q,ident,'INVALID','Clipe excluído do motor local');return
    if not editorial.required(q) and (not score_publishable(row['score']) or not score_publishable(exists['score'])):
        update(q,ident,'INVALID','Nota atual de 85 pontos ou menos; arquivo preservado');return
    if not row['approved_at']:
        update(q,ident,'EXPIRED','A aprovação expirou; revisar novamente');return
    try:
        payload=json.loads(row['payload'])
        settings=payload['settings']
        live=payload.get('approved_live_id')
        batch_end=payload.get('approval_expires_at')
        batch=isinstance(live,str) and bool(re.fullmatch(r'[A-Za-z0-9_-]{1,160}',live))
        # Only a reviewed, explicit live batch receives the disclosed eight-day scheduling window.
        expiry=float(row['approved_at'])+DAY
        if batch:
            if type(batch_end) not in (int,float) or not math.isfinite(batch_end) or not float(row['approved_at'])<batch_end<=float(row['approved_at'])+8*DAY:raise ValueError('Prazo de aprovação inválido')
            expiry=batch_end
        elif batch_end is not None:raise ValueError('Prazo sem aprovação de lote')
        if now>expiry:
            update(q,ident,'EXPIRED','A aprovação expirou; revisar novamente');return
        if settings.get('content_preview_confirmed') is not True or settings.get('express_consent_given') is not True:
            raise ValueError('Consentimento ausente')
        p=clip_path(q.source,row['filename'])
        if digest(p)!=row['digest']:raise ValueError('Vídeo alterado')
    except (OSError,ValueError,KeyError,TypeError):
        update(q,ident,'INVALID','Arquivo ou autorização inválida');return
    # Preflight GET can be retried: no media transfer or creation has happened.
    try:account,info=creator(key)
    except Exception:return
    if str(account)!=payload['account']:
        update(q,ident,'INVALID','Conta mudou; revisar novamente');return
    if batch and info.get('public_only_direct') is not True:
        update(q,ident,'INVALID','A publicação pública exclusiva mudou; revisar novamente');return
    if info.get('creator',{}).get('canPostMore') is not True:return
    limits=info.get('postingLimits',{})
    levels=[x.get('value') for x in info.get('privacyLevels',[]) if isinstance(x,dict)]
    if settings.get('privacy_level') not in levels:
        update(q,ident,'INVALID','Privacidade mudou; revisar novamente');return
    try:
        if row['duration']>float(limits['maxVideoDurationSec']):raise ValueError()
        for field in ('allow_comment','allow_duet','allow_stitch'):
            if settings.get(field) is True and not limits.get('interactionSettings',{}).get(field,{}).get('enabled'):raise ValueError()
    except (ValueError,TypeError,KeyError):
        update(q,ident,'INVALID','Permissões mudaram; revisar novamente');return
    if (q.home/'pause').exists():return
    if editorial.score(q,ident,row['digest'],row['score']) is None:return
    # Any uncertain attempt remains HOLD. No retry of POST, even on network loss.
    update(q,ident,'HOLD','Envio iniciado; conferir se interrompido',attempted_at=now)
    try:
        url=upload(key,p)
        if (q.home/'pause').exists():
            update(q,ident,'HOLD','Pausado após hospedagem; conferir antes de novo envio');return
        result=request(key,'/posts',{'content':payload['caption'],'mediaItems':[{'type':'video','url':url}],
                'platforms':[{'platform':'tiktok','accountId':account}],'tiktokSettings':settings,'publishNow':True})
        post=result['post']; remote=post.get('_id')
        if not remote:raise ValueError('Resposta sem ID')
        update(q,ident,'SUBMITTED','Solicitação registrada',remote_id=remote,checked_at=0)
    except Exception:
        update(q,ident,'HOLD','Envio sem confirmação; confira o painel do Zernio')

def tick(q):
    q.scan()
    key=get_key()
    with (q.home/'submit.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return
        init_submissions(q.db)
        sync(q,key)
        process(q,key)

def show(q):
    init_submissions(q.db)
    print('Publicador:', 'PAUSADO' if (q.home/'pause').exists() else 'HABILITADO (apenas vídeos aprovados)')
    print(f'Intervalo mínimo: 20 minutos | teto local: 15 tentativas por 24h | nota acima de {editorial.minimum(q)}, maiores notas primeiro')
    for row in q.db.execute("""SELECT c.id,c.score,c.caption,coalesce(s.state,c.state) AS state,s.remote_id,s.post_url,s.note
       FROM clips c LEFT JOIN zernio_submissions s ON c.id=s.clip_id ORDER BY c.created DESC"""):
        print(row['id'],row['state'],row['score'],row['caption'])
        if row['post_url']:print(row['post_url'])
        if row['note']:print(row['note'])

def main():
    os.umask(0o077)
    p=argparse.ArgumentParser()
    p.add_argument('command',choices=['status','once','run','pause','resume'])
    a=p.parse_args()
    q=Queue()
    try:
        if a.command=='status':show(q);return
        if a.command=='pause':(q.home/'pause').touch();print('Novos envios pausados; um envio em curso pode concluir.');return
        if a.command=='resume':
            if input('Retomar somente os envios já aprovados? Digite RETOMAR: ')=='RETOMAR':(q.home/'pause').unlink(missing_ok=True)
            return
        with (q.home/'worker.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            while not (q.home/'stop.request').exists():
                try:tick(q)
                except Exception as e:print('Aguardando:',type(e).__name__,flush=True)
                if a.command=='once':show(q);return
                for _ in range(POLL//2):
                    if (q.home/'stop.request').exists():return
                    time.sleep(2)
    finally:q.db.close()

if __name__=='__main__':main()
