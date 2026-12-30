"""Zernio connector: explicit per-video approval, no background login or automatic consent."""
import argparse
import fcntl
import json
import os
import time
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.parse import urlsplit, quote
from publisher_local.queue_local import Queue, HOME, clip_path, digest

BASE='https://zernio.com/api/v1'
USERNAME='clipesd.s.s'

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        raise RuntimeError('Redirecionamento inesperado')

def request(key,path,body=None):
    headers={'Authorization':'Bearer '+key,'Accept':'application/json'}
    if body is not None:headers['Content-Type']='application/json'
    req=Request(BASE+path,headers=headers,data=None if body is None else json.dumps(body).encode())
    with build_opener(NoRedirect()).open(req,timeout=45) as r:
        return json.load(r)

def get_key():
    p=HOME/'zernio.key'
    if p.is_symlink() or not p.is_file() or p.stat().st_mode&0o077:
        raise ValueError('Chave ausente ou permissões inseguras')
    return p.read_text().strip()

def creator(key):
    accounts=request(key,'/accounts')['accounts']
    matches=[a for a in accounts if a.get('platform')=='tiktok' and str(a.get('username','')).lstrip('@').lower()==USERNAME]
    if len(matches)!=1:raise ValueError('Conta TikTok esperada não identificada de forma única')
    ident=matches[0].get('_id') or matches[0].get('id')
    if not ident:raise ValueError('Conta sem ID')
    info=request(key,'/accounts/'+quote(str(ident),safe='')+'/tiktok/creator-info?mediaType=video')
    # Business connection posts videos publicly only; confirm both lane and exact allowed value.
    metadata=matches[0].get("metadata")
    privacy=[x.get("value") for x in info.get("privacyLevels",[]) if isinstance(x,dict) and x.get("value")]
    info["public_only_direct"]=isinstance(metadata,dict) and metadata.get("apiFlavor")=="business" and privacy==["PUBLIC_TO_EVERYONE"]
    return ident,info

def ask(prompt):
    while True:
        v=input(prompt+' (s/n): ').strip().lower()
        if v in ('s','n'):return v=='s'

def upload(key,p):
    info=request(key,'/media/presign',{'filename':p.name,'contentType':'video/mp4','size':p.stat().st_size})
    url=info['uploadUrl']; public=info['publicUrl']
    dest=urlsplit(url); pub=urlsplit(public)
    if dest.scheme!='https' or not dest.hostname or not dest.hostname.endswith('.r2.cloudflarestorage.com'):
        raise ValueError('Host de upload não reconhecido')
    if pub.scheme!='https' or pub.hostname!='media.zernio.com':raise ValueError('Host público inesperado')
    # Stream local file without loading the whole MP4 into memory; no API key sent to storage.
    with p.open('rb') as stream:
        req=Request(url,data=stream,method='PUT',headers={'Content-Type':'video/mp4','Content-Length':str(p.stat().st_size)})
        with build_opener(NoRedirect()).open(req,timeout=180) as r:
            if r.status not in (200,201,204):raise RuntimeError('Upload não confirmado')
    return public

def init_submissions(db):
    db.execute('CREATE TABLE IF NOT EXISTS zernio_submissions(clip_id TEXT PRIMARY KEY, digest TEXT UNIQUE NOT NULL,state TEXT NOT NULL,remote_id TEXT)')
    columns={r[1] for r in db.execute('PRAGMA table_info(zernio_submissions)')}
    for name,typ in [('payload','TEXT'),('approved_at','REAL'),('attempted_at','REAL'),('checked_at','REAL DEFAULT 0'),('post_url','TEXT'),('note','TEXT DEFAULT \'\'')]:
        if name not in columns:db.execute('ALTER TABLE zernio_submissions ADD COLUMN '+name+' '+typ)
    db.commit()

def main():
    os.umask(0o077)
    ap=argparse.ArgumentParser()
    ap.add_argument('command',choices=['check','submit','enqueue'])
    ap.add_argument('clip_id',nargs='?')
    args=ap.parse_args()
    key=get_key()
    account,info=creator(key)
    print('TikTok: @'+USERNAME)
    levels=[x['value'] for x in info.get('privacyLevels',[]) if isinstance(x,dict) and x.get('value')]
    limits=info.get('postingLimits',{})
    print('Privacidade disponível:',', '.join(levels))
    print('Duração máxima:',limits.get('maxVideoDurationSec'))
    print('Pode postar:',info.get('creator',{}).get('canPostMore'))
    if args.command=='check':
        print('ZERNIO_CREATOR_OK — nenhuma mídia enviada')
        return
    if not args.clip_id:raise ValueError('Informe o ID do clipe')
    if info.get('creator',{}).get('canPostMore') is not True:raise ValueError('TikTok não confirmou disponibilidade para publicar')
    if not levels:raise ValueError('Sem opções de privacidade')
    with (HOME/'submit.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        q=Queue()
        try:
            init_submissions(q.db)
            row=q.db.execute('SELECT * FROM clips WHERE id=?',(args.clip_id,)).fetchone()
            if not row or row['state'] not in ('REVIEW','READY'):raise ValueError('Clipe indisponível')
            if q.db.execute('SELECT 1 FROM zernio_submissions WHERE clip_id=? OR digest=?',(row['id'],row['digest'])).fetchone():
                raise ValueError('Já existe tentativa; confira o painel do Zernio antes de qualquer novo envio')
            p=clip_path(q.source,row['filename'])
            if digest(p)!=row['digest']:raise ValueError('Arquivo alterado')
            if row['duration']>float(limits['maxVideoDurationSec']):raise ValueError('Duração acima do permitido')
            print('Arquivo para visualizar no CortaLive:',p.name)
            print('Legenda sugerida:',row['caption'])
            print('Revise o vídeo inteiro no CortaLive antes de continuar.')
            if not ask('Já visualizou este vídeo e possui direitos sobre imagens, áudio e conteúdo?'):return
            caption=input('Legenda (Enter para manter a sugerida): ').strip() or row['caption']
            if len(caption)>2200:raise ValueError('Legenda muito longa')
            for i,level in enumerate(levels,1):print(i,level)
            while True:
                answer=input('Selecione a privacidade pelo número (0 cancela): ').strip()
                if answer=='0':return
                if answer.isdecimal() and 1<=int(answer)<=len(levels):
                    n=int(answer);break
                print('Escolha um número válido.')
            settings={'privacy_level':levels[n-1]}
            for field,label in [('allow_comment','Permitir comentários'),('allow_duet','Permitir duetos'),('allow_stitch','Permitir costuras')]:
                item=limits.get('interactionSettings',{}).get(field)
                if not isinstance(item,dict):raise ValueError('Configuração de interação indisponível')
                settings[field]=ask(label) if item.get('enabled') else False
            commercial=info.get('commercialContentTypes',[])
            if not any(x.get('value')=='none' for x in commercial if isinstance(x,dict)):raise ValueError('Opções comerciais indisponíveis')
            if ask('Este vídeo contém publicidade, parceria paga ou promoção comercial?'):
                print('Use o compositor do Zernio para configurar a divulgação comercial. Nada enviado.');return
            print('Conta: @'+USERNAME,'| Privacidade:',settings['privacy_level'],'| Legenda:',caption)
            print('O arquivo será hospedado em URL pública pelo Zernio e poderá ficar armazenado no serviço. '+('O worker publicará quando chegar a vez deste vídeo.' if args.command=='enqueue' else 'O envio publica o vídeo no TikTok.'))
            print('Confirme a política de compartilhamento musical e os termos do TikTok: https://www.tiktok.com/legal/page/global/music-usage-confirmation/en')
            if input('Se revisou e consente expressamente com este envio, digite PUBLICAR: ').strip()!='PUBLICAR':return
            if digest(p)!=row['digest']:raise ValueError('Arquivo mudou após revisão')
            # Durable hold before any transfer; ambiguous network outcomes are never blindly retried.
            settings.update(content_preview_confirmed=True,express_consent_given=True)
            if args.command=='enqueue':
                payload=json.dumps({'account':str(account),'caption':caption,'settings':settings},ensure_ascii=False)
                q.db.execute('INSERT INTO zernio_submissions(clip_id,digest,state,payload,approved_at) VALUES(?,?,?,?,?)',
                             (row['id'],row['digest'],'QUEUED',payload,time.time()))
                q.db.commit()
                print('APROVADO_NA_FILA — o vídeo ainda não foi enviado.')
                return
            q.db.execute('INSERT INTO zernio_submissions(clip_id,digest,state,attempted_at) VALUES(?,?,?,?)',(row['id'],row['digest'],'HOLD',time.time()))
            q.db.commit()
            public=upload(key,p)
            data=request(key,'/posts',{'content':caption,'mediaItems':[{'type':'video','url':public}],
                'platforms':[{'platform':'tiktok','accountId':account}],'tiktokSettings':settings,'publishNow':True})
            post=data['post']
            remote=post.get('_id')
            if not remote:raise RuntimeError('Resposta sem ID; confira o painel')
            q.db.execute("UPDATE zernio_submissions SET state=?,remote_id=? WHERE clip_id=?",
                         ('SUBMITTED',remote,row['id']))
            q.db.commit()
            print('Solicitação registrada no Zernio:',remote,'Status:',post.get('status'))
            print('Confira o resultado no painel. Solicitação registrada não garante publicação concluída.')
        finally:q.db.close()

if __name__=='__main__':
    try:main()
    except Exception as exc:
        print('Operação interrompida:',type(exc).__name__)
        print('Se houve tentativa de envio, consulte o painel antes de repetir. Nenhuma chave exibida.')
        raise SystemExit(1)
