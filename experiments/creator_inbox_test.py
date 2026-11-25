"""One-off Creator Inbox delivery experiment. No automatic public posting."""
import contextlib
import fcntl
import json
import os
import time
from publisher_local.queue_local import Queue, HOME, clip_path, digest, connect_source
from publisher_local.zernio_send import USERNAME, creator, get_key, request, upload, init_submissions
from publisher_local.ui_api import listing

def main():
    os.umask(0o077)
    if not (HOME/'pause').exists():
        raise SystemExit('Pause os envios em Publicações antes do teste.')
    q=Queue()
    try:
        with (HOME/'submit.lock').open('a') as lock:
            try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:raise SystemExit('Existe um envio em andamento. Não foi feito novo envio.')
            init_submissions(q.db)
            if q.db.execute("SELECT 1 FROM zernio_submissions WHERE state='HOLD' LIMIT 1").fetchone():
                raise SystemExit('Existe um envio sem confirmação. Confira o painel antes de testar.')
            rows=[r for r in listing()['clips'] if r['state'] in ('REVIEW','READY') and r.get('audio_ready')]
            if not rows:raise SystemExit('Nenhum clipe novo com análise concluída. Não foi enviado nada.')
            for i,r in enumerate(rows,1):
                print(i,r['id'],r['source_name'],r['score'],r.get('caption') or r.get('fallback_caption') or '')
            n=input('Número de um clipe novo, já revisado (0 cancela): ').strip()
            if not n.isdecimal() or not 1<=int(n)<=len(rows):return
            selected=rows[int(n)-1]
            row=q.db.execute('SELECT * FROM clips WHERE id=?',(selected['id'],)).fetchone()
            with contextlib.closing(connect_source(q.source)) as source:
                if not source.execute('SELECT 1 FROM clips WHERE id=? AND filename=?',(row['id'],row['filename'])).fetchone():
                    raise SystemExit('Clipe não existe mais no motor.')
            if row['state'] not in ('REVIEW','READY') or q.db.execute('SELECT 1 FROM zernio_submissions WHERE clip_id=? OR digest=?',(row['id'],row['digest'])).fetchone():
                raise SystemExit('Clipe já reservado ou enviado.')
            p=clip_path(q.source,row['filename'])
            if digest(p)!=row['digest']:raise SystemExit('Arquivo alterado.')
            key=get_key()
            account,info=creator(key)
            levels=[x.get('value') for x in info.get('privacyLevels',[]) if isinstance(x,dict)]
            limits=info.get('postingLimits',{})
            if 'PUBLIC_TO_EVERYONE' not in levels or info.get('creator',{}).get('canPostMore') is not True:
                raise SystemExit('Conta não confirmou as permissões necessárias ao teste.')
            if row['duration']>float(limits['maxVideoDurationSec']):raise SystemExit('Duração acima do limite.')
            if not any(x.get('value')=='none' for x in info.get('commercialContentTypes',[]) if isinstance(x,dict)):
                raise SystemExit('Opção não comercial indisponível.')
            print('Conta: @'+USERNAME,'| Clipe:',p.name)
            suggested=selected.get('caption') or selected.get('fallback_caption') or ''
            print('Legenda sugerida:',suggested)
            caption=input('Legenda (Enter mantém sugestão): ').strip() or suggested
            if not caption or len(caption)>2200:raise SystemExit('Legenda inválida.')
            print('Somente rascunho na caixa de entrada do TikTok; não será publicado por este teste.')
            print('O MP4 será hospedado pelo Zernio em URL pública e pode permanecer armazenado.')
            print('Política musical: https://www.tiktok.com/legal/page/global/music-usage-confirmation/en')
            print('Confirme apenas se viu o vídeo inteiro, possui direitos de uso, ele não é comercial, nunca foi postado manualmente e aceita a política musical e este envio.')
            if input('Digite ENVIAR RASCUNHO para autorizar: ').strip()!='ENVIAR RASCUNHO':return
            if not (HOME/'pause').exists() or digest(p)!=row['digest']:raise SystemExit('Condições mudaram; nada enviado.')
            settings={'draft':True,'privacy_level':'PUBLIC_TO_EVERYONE','allow_comment':False,'allow_duet':False,'allow_stitch':False,'content_preview_confirmed':True,'express_consent_given':True}
            payload=json.dumps({'account':str(account),'caption':caption,'settings':settings},ensure_ascii=False)
            q.db.execute('INSERT INTO zernio_submissions(clip_id,digest,state,payload,approved_at,attempted_at,note) VALUES(?,?,?,?,?,?,?)',
                (row['id'],row['digest'],'HOLD',payload,time.time(),time.time(),'Teste rascunho: conferir painel antes de repetir'))
            q.db.commit()
            public=upload(key,p)
            result=request(key,'/posts',{'content':caption,'mediaItems':[{'type':'video','url':public}],
                'platforms':[{'platform':'tiktok','accountId':account}],'tiktokSettings':settings,'publishNow':True})
            post=result['post']
            remote=post.get('_id')
            if not remote:raise RuntimeError('Sem ID remoto')
            platforms=post.get('platforms',[])
            item=platforms[0] if len(platforms)==1 and platforms[0].get('platform')=='tiktok' else {}
            is_draft=(item.get('platformSpecificData') or {}).get('isDraft') is True
            failed=post.get('status') in ('failed','cancelled') or item.get('status') in ('failed','cancelled')
            confirmed=is_draft and not item.get('platformPostUrl') and item.get('status')=='published' and post.get('status')=='published'
            state='FAILED' if failed else 'DRAFT' if confirmed else 'HOLD' if item.get('platformPostUrl') else 'SUBMITTED'
            q.db.execute('UPDATE zernio_submissions SET state=?,remote_id=?,checked_at=0,note=? WHERE clip_id=?',
                (state,str(remote),'Teste Creator Inbox; finalizar somente no TikTok',row['id']))
            q.db.commit()
            print('ID Zernio:',remote,'| Estado:',state)
            if confirmed:print('RASCUNHO_ENTREGUE — abra a caixa de entrada do TikTok.')
            elif failed:print('Envio recusado. Confira o erro no painel, não repita automaticamente.')
            else:print('Confirmação pendente. Confira a caixa de entrada e o painel; não repita.')
    finally:q.db.close()

if __name__=='__main__':
    try:main()
    except Exception as e:
        print('Teste interrompido:',type(e).__name__)
        print('Confira o painel antes de repetir. Nenhuma chave exibida.')
        raise SystemExit(1)
