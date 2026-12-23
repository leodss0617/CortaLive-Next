"""Phone-side VPS deletion. Remote acknowledgement precedes removing the local copy."""
import json, re, sqlite3
from contextlib import closing
from urllib.request import Request,build_opener,HTTPRedirectHandler
from urllib.error import HTTPError
from .hybrid_client import HybridClient,load_config

class Unconfirmed(ValueError):pass

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        return None

def confirm_remote(home,ident,sha,size):
    cfg=load_config(home)
    if not cfg.get('enabled') or not cfg.get('media_consent'):
        raise Unconfirmed('Pareie a VPS antes de apagar. O clipe do celular foi preservado.')
    client=HybridClient(cfg['endpoint'],cfg['token'],timeout=8)
    body=json.dumps({'sha256':sha,'size':size},separators=(',',':')).encode()
    req=Request(client.origin+'/api/vps-inbox/'+ident+'/delete',data=body,
                headers={'Authorization':'Bearer '+client.token,'Content-Type':'application/json',
                         'X-CortaLive-Media-Consent':'yes'},method='POST')
    try:
        with build_opener(NoRedirect()).open(req,timeout=8) as r:
            if r.status!=200:raise Unconfirmed('VPS não confirmou a exclusão. Tente novamente.')
            return json.loads(r.read(4096))
    except (OSError,HTTPError,ValueError):
        raise Unconfirmed('VPS não confirmou a exclusão. O clipe do celular foi preservado. Tente novamente.') from None

def delete_both(ident,sha,size,remote,local):
    if not re.fullmatch('[a-f0-9]{32}',ident) or not isinstance(sha,str) or not re.fullmatch('[a-f0-9]{64}',sha) or type(size) is not int or not 0<size<=384*1024*1024:
        raise Unconfirmed('Recibo inválido; nada excluído.')
    ack=remote(ident,sha,size)
    if not isinstance(ack,dict) or ack.get('ok') is not True or ack.get('state')!='DELETED' or (ack.get('clip_id'),ack.get('sha256'),ack.get('size'))!=(ident,sha,size):
        raise Unconfirmed('VPS não confirmou a exclusão. O clipe do celular foi preservado.')
    result=local()
    if result.get('ok') is not True:raise Unconfirmed('VPS confirmou; falta concluir no celular. Tente novamente.')
    return dict(result,local_only=False,remote_delete_state='DONE')

def delete_received(ui,ident,defer=False):
    """Return None for non-VPS clips; never fall back to legacy delete for a VPS clip."""
    from .export_registry import sha256
    src=ui.SOURCE
    with closing(sqlite3.connect((src/'next.sqlite3').resolve().as_uri()+'?mode=ro',uri=True,timeout=5)) as c:
        col={v[1] for v in c.execute('PRAGMA table_info(clips)')}
        if 'delivery_origin' not in col:
            if (src/'vps-receiver-only.enabled').is_file():
                raise Unconfirmed('Atualização do receptor necessária; exclusão não iniciada.')
            return None
        item=c.execute('SELECT filename,delivery_origin FROM clips WHERE id=?',(ident,)).fetchone()
        if item is None or item[1]!='vps':return None
        try: receipt=c.execute('SELECT sha256,size FROM vps_delivery_receipts WHERE id=?',(ident,)).fetchone()
        except sqlite3.Error:raise Unconfirmed('Recibo da VPS indisponível; nada excluído.') from None
        if not receipt:raise Unconfirmed('Recibo da VPS indisponível; nada excluído.')
        name=item[0]; p=src/'clips'/name
        if c.execute('SELECT 1 FROM clips WHERE filename=? AND id<>?',(name,ident)).fetchone():
            raise Unconfirmed('O arquivo no celular não é exclusivo deste clipe.')
        if c.execute("SELECT 1 FROM clip_edits WHERE parent_id=? AND lower(state) NOT IN ('done','error','failed','cancelled','canceled')",(ident,)).fetchone():
            raise Unconfirmed('Clipe em edição. Aguarde para excluir.')
        qpath=ui.HOME/'queue.sqlite3'
        if qpath.is_file():
            with closing(sqlite3.connect(qpath.resolve().as_uri()+'?mode=ro',uri=True,timeout=5)) as q:
                if q.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='zernio_submissions'").fetchone() and q.execute("SELECT 1 FROM zernio_submissions WHERE clip_id=? AND state IN ('HOLD','SUBMITTED')",(ident,)).fetchone():
                    raise Unconfirmed('Publicação ainda pendente. Aguarde para excluir.')
        if p.name!=name or not name.lower().endswith('.mp4') or p.is_symlink():raise Unconfirmed('Nome de clipe inválido; nada excluído.')
        sha,size=receipt
        if not p.is_file() or p.stat().st_size!=size or sha256(p)!=sha:
            raise Unconfirmed('O arquivo no celular não confere com o recibo; nada excluído.')
    if defer:
        result=ui.delete_local(ident,propagate=False)
        if result.get('ok') is not True:raise Unconfirmed('Não foi possível mover o clipe para a lixeira.')
        return dict(result,local_only=False,remote_delete_state='TRASH')
    return delete_both(ident,sha,size,lambda *v:confirm_remote(ui.HOME,*v),
        lambda:ui.delete_local(ident,propagate=False))
