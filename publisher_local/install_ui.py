#!/usr/bin/env python3
"""Install ONLY the Publisher UI on the tested local engine baseline; rollback on failure."""
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.request import Request,urlopen

BASE='f3581e848c46cdb49d7539a4eb1db17d0f5db2be'
PUBLISHER_LOCAL_FREE_RELEASE='b631468b3950b58fe03cb143228729f4e803e072'
PREVIOUS='469d88d8e2fbd30479d9f1290fe25f086927c2bd'
PREVIOUS_CONTEXT='13d1206eed45b3c2c9bd48ffe46fe5165107a3a9'
PREVIOUS_CONSERVATIVE='e58bb84a63d1a6fb3207a5ed22b3d7b724d858f2'
PREVIOUS_STATUS='e8619ac0f553f7c999bbfe0650a9a521e24aca4f'
PREVIOUS_FILTERS='eb96284d4940cef5e79b8a6ea4ecdec9ae36fa6a'
PREVIOUS_QUOTES='474cfc11d381b9ecf4aa85f936a606295a1c8638'
PREVIOUS_AUTO_THUMBS='6d80a3da82ad399b83020d172cf17bcded67f5ae'
PREVIOUS_CONSENT='d637613d397506ca7252ac8f20168059ac4e60ec'
PREVIOUS_SHORT='625138fd7d10a6ab938f335254ff339a6d909c25'
PREVIOUS_HOURLY='13ac200de32340c3d18816d18e784a0c831a8f5c'
PREVIOUS_STUDIO='f80621a81c16467ed7822090ebfa4a5961f667e6'
PREVIOUS_TAGS='64e7037715cc3cba67a3693b8e8a29b4a63ea1da'
PREVIOUS_GALLERY='6ed04c60242d5f741c258a266b72b76252f20d38'
PREVIOUS_DELETE='7fbdb783582fc1926153f765e59565ff47b2e9a9'
PREVIOUS_AUDIO_GATE='03c742366dec5157bb00366563fd170078186bb1'
PREVIOUS_PROGRESS='7a157e539635f0465c7fc91696a87d82a56ce9e6'
PREVIOUS_PARALLEL='d44e89ea97356853828d2bf26483e7845d59339f'
PREVIOUS_FIFO='784a2375d80fe3a1d8bf717c14e4647db470c745'
PREVIOUS_TWO_MODES='ed498a23367edff41ee881419a62a3177a0e460d'
PREVIOUS_DIRECT_DRAFT='077ed494b4fdf68071818ba44ad934a06ce7e379'
PREVIOUS_SERIES='f52bcea6758f4b8ed7cb8e3ebbbb81fe974fd95e'
PREVIOUS_CONTEXT_TITLES='dc9fe6fe297b46e9db798f012f86aa276389c7d1'
PREVIOUS_SMALL_PILOT='9d8f367edfc2d50486ca0bc5065de5bbe04174f2'
PREVIOUS_REFINED='b3c848a6d2ead8abd4773ee9ecc1d0d437f50109'
PREVIOUS_VISUAL='1b55b9538d45342834a978dee6c8418840ad9ea7'
PREVIOUS_RESOURCE_MODE='35773d223848664149e8fdd1d30881d70b406da9'
PREVIOUS_ADAPTIVE_SWAP='3ef9a7128274910c26147cf405a420f5fb3b35d9'
PREVIOUS_GEMINI='4bf8ce7d21ae742dd1411bca111299cbb6dbb9c8'
PREVIOUS_GEMINI_KEY='12f95709ea5c5e67c8451cc99c8dfb50927b43d1'
PREVIOUS_GEMINI_COMPAT='6b57040802f3ae43b7c41ff7e7e1f70da0d91eec'
PREVIOUS_GEMINI_MOBILE='b743277f6139041a3895f4f96397cfc999d1260d'
PREVIOUS_GEMINI_31='514579c6ae21945d1cc986a446fee21210d1fd7e'
PREVIOUS_GEMINI_OBSERVABILITY='45b454b36978be16448d6235eaf3f60a6c0bcb66'
CLONE=Path(__file__).resolve().parent.parent
LIVE=Path.home()/'CortaLive-Next'
DATA=Path.home()/'.cortalive-termux'
PUB=Path.home()/'.cortalive-publisher-local'
BACKUPS=Path.home()/'CortaLive-Backups'
EXISTING=('core/engine.py','core/render_queue_v28.py','core/camera_single.py','web/app.js','web/index.html','web/style.css')
NEW=('core/clip_series.py','core/heavy_work.py','core/resource_mode.py','publisher_local/queue_local.py','publisher_local/zernio_send.py','publisher_local/ui_api.py','publisher_local/metadata.py','publisher_local/safe_caption.py','publisher_local/local_writer.py','publisher_local/context_audio.py','publisher_local/context_worker.py','publisher_local/refine_audio.py','publisher_local/visual_context.py','publisher_local/gemini_api.py','publisher_local/gemini_worker.py','publisher_local/requirements-timezone.txt')
FILES=EXISTING+NEW
STATES=('QUEUED','CONNECTING','CAPTURING','RECONNECTING','ANALYZING','RENDERING')
SUP=LIVE/'scripts/termux-server.sh'

def git(*args):
    return subprocess.check_output(['git','-C',str(CLONE),*args],stderr=subprocess.DEVNULL)

def sha(b):return hashlib.sha256(b).hexdigest()
def new_manifest():return {'_base_commit':PUBLISHER_LOCAL_FREE_RELEASE}

def api(path,auth=True):
    headers={}
    if auth:headers['Authorization']='Bearer '+(DATA/'token.txt').read_text().strip()
    with urlopen(Request('http://127.0.0.1:8766'+path,headers=headers),timeout=8) as r:
        return json.load(r)

def idle():
    with sqlite3.connect((DATA/'next.sqlite3').resolve().as_uri()+'?mode=ro',uri=True,timeout=5) as db:
        n=db.execute('SELECT COUNT(*) FROM jobs WHERE state IN ('+','.join('?' for _ in STATES)+')',STATES).fetchone()[0]
        m=db.execute("SELECT COUNT(*) FROM marks WHERE status IN ('pending','rendering')").fetchone()[0]
    status=api('/api/status')
    if n or m or status.get('active_captures')!=0 or any(j.get('state') in STATES for j in status['jobs']) or any(m.get('status') in ('pending','rendering') for m in status['marks']):
        raise RuntimeError('Existem lives, tarefas ou marcações ativas. Aguarde repouso.')
    proc=subprocess.check_output(['ps','-A','-o','args='],text=True,timeout=5)
    if any(line.strip().split()[0].rsplit('/',1)[-1] in ('ffmpeg','streamlink') for line in proc.splitlines() if line.strip()):
        raise RuntimeError('FFmpeg ou Streamlink em execução. Aguarde repouso.')

def safe_path(p):
    if p.is_symlink() or any(parent.is_symlink() for parent in p.parents if parent!=Path('/')):
        raise RuntimeError('Caminho simbólico não permitido: '+p.name)

def write(p,b,mode):
    safe_path(p)
    p.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix='.publisher-',dir=p.parent)
    try:
        with os.fdopen(fd,'wb') as f:
            f.write(b);f.flush();os.fsync(f.fileno());os.fchmod(f.fileno(),mode)
        os.replace(tmp,p)
    finally:Path(tmp).unlink(missing_ok=True)

def supervisor(cmd):
    subprocess.run(['bash',str(SUP),cmd],check=True,timeout=45)

def reload_context_worker(was_active,context_home=None):
    stop_flag=Path(context_home or (Path.home()/'.cortalive-publisher-local'))/'context.stop'
    if not was_active or stop_flag.exists():return False
    subprocess.run(['bash',str(CLONE/'publisher_local/context_service.sh'),'reload'],check=True,timeout=120)
    return True

def wait_context_worker(timeout=30,context_home=None):
    """The supervisor starts the worker asynchronously; verify its lock via the API."""
    stop_flag=Path(context_home or PUB)/'context.stop'
    deadline=time.monotonic()+timeout
    while True:
        if stop_flag.exists():
            return api('/api/publisher/status')
        try:
            status=api('/api/publisher/status')
            if status.get('context_service')=='ACTIVE':return status
        except OSError:
            pass
        if time.monotonic()>=deadline:
            raise RuntimeError('Worker de contexto não voltou após o reload (30s). Confira context-worker.log.')
        time.sleep(1)

def restore(backup,manifest):
    for rel in FILES:
        dst=LIVE/rel
        entry=manifest[rel]
        if entry is None:
            dst.unlink(missing_ok=True)
        else:
            data=(backup/rel).read_bytes()
            if sha(data)!=entry['sha']:raise RuntimeError('Backup não confere: '+rel)
            write(dst,data,entry['mode'])

def main():
    os.umask(0o077)
    if CLONE.resolve()==LIVE.resolve() or CLONE.name!='CortaLive-Publisher-Local' or not SUP.is_file():
        raise RuntimeError('Candidato e motor local não conferem.')
    git('merge-base','--is-ancestor',PUBLISHER_LOCAL_FREE_RELEASE,'HEAD')
    if str(CLONE) not in sys.path:sys.path.insert(0,str(CLONE))
    from publisher_local.gemini_worker import PACIFIC, TIMEZONE_INSTALL
    if PACIFIC is None:raise RuntimeError('Fuso IANA ausente. Instale com: '+TIMEZONE_INSTALL)
    if not (PUB/'zernio.key').is_file():raise RuntimeError('Configure o Zernio primeiro.')
    if git('status','--porcelain','--',*FILES).strip():raise RuntimeError('Arquivos do candidato alterados localmente.')
    candidate={rel:git('show','HEAD:'+rel) for rel in FILES}
    for rel in FILES:
        if (CLONE/rel).read_bytes()!=candidate[rel]:raise RuntimeError('Candidato mudou: '+rel)
        if rel.endswith('.py'):compile(candidate[rel],rel,'exec')
    node=shutil.which('node')
    if node:
        subprocess.run([node,'--check',str(CLONE/'web/app.js')],check=True,timeout=20)
    # Run offline tests before stopping the motor.
    subprocess.run([sys.executable,'-m','unittest','publisher_local.test_queue','publisher_local.test_background','publisher_local.test_ui_api','publisher_local.test_metadata','publisher_local.test_local_writer','publisher_local.test_refine_audio','publisher_local.test_safe_caption','publisher_local.test_context_worker','publisher_local.test_visual_context','publisher_local.test_clip_series','publisher_local.test_gemini_api','publisher_local.test_gemini_worker','publisher_local.test_install_ui','-q'],cwd=CLONE,check=True,timeout=120)
    for rel in FILES:
        p=LIVE/rel;safe_path(p)
        if p.exists():
            b=p.read_bytes()
            valid=b==candidate[rel]
            if not valid:
                for rev in (PUBLISHER_LOCAL_FREE_RELEASE,BASE,PREVIOUS,PREVIOUS_CONTEXT,PREVIOUS_CONSERVATIVE,PREVIOUS_STATUS,PREVIOUS_FILTERS,PREVIOUS_QUOTES,PREVIOUS_AUTO_THUMBS,PREVIOUS_CONSENT,PREVIOUS_SHORT,PREVIOUS_HOURLY,PREVIOUS_STUDIO,PREVIOUS_TAGS,PREVIOUS_GALLERY,PREVIOUS_DELETE,PREVIOUS_AUDIO_GATE,PREVIOUS_PROGRESS,PREVIOUS_PARALLEL,PREVIOUS_FIFO,PREVIOUS_TWO_MODES,PREVIOUS_DIRECT_DRAFT,PREVIOUS_SERIES,PREVIOUS_CONTEXT_TITLES,PREVIOUS_SMALL_PILOT,PREVIOUS_REFINED,PREVIOUS_VISUAL,PREVIOUS_RESOURCE_MODE,PREVIOUS_ADAPTIVE_SWAP,PREVIOUS_GEMINI,PREVIOUS_GEMINI_KEY,PREVIOUS_GEMINI_COMPAT,PREVIOUS_GEMINI_MOBILE,PREVIOUS_GEMINI_31,PREVIOUS_GEMINI_OBSERVABILITY):
                    try:
                        if b==git('show',rev+':'+rel):valid=True;break
                    except subprocess.CalledProcessError:pass
            if not valid:raise RuntimeError('Motor local diferente da base testada: '+rel+'. Nenhum arquivo alterado.')
        elif rel in EXISTING:raise RuntimeError('Arquivo original ausente: '+rel)
    if all((LIVE/rel).is_file() and (LIVE/rel).read_bytes()==candidate[rel] for rel in FILES):
        api('/api/publisher/status');api('/api/publisher/gemini');print('PUBLISHER_UI_JA_INSTALADA');return
    idle()
    publisher_before=api('/api/publisher/status')
    context_was_active=publisher_before.get('context_service')=='ACTIVE'
    BACKUPS.mkdir(mode=0o700,exist_ok=True)
    backup=Path(tempfile.mkdtemp(prefix='publisher-ui-',dir=BACKUPS))
    manifest=new_manifest()
    for rel in FILES:
        p=LIVE/rel
        if p.is_file():
            b=p.read_bytes();target=backup/rel
            target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(b)
            manifest[rel]={'sha':sha(b),'mode':p.stat().st_mode&0o777}
        else:manifest[rel]=None
    (backup/'manifest.json').write_text(json.dumps(manifest))
    print('Backup:',backup,flush=True)
    idle()
    stopped=False
    installed=False
    try:
        supervisor('stop');stopped=True
        # Do not modify a running engine even if the supervisor returned early.
        for _ in range(10):
            try:api('/health',False)
            except OSError:break
            time.sleep(1)
        else:raise RuntimeError('Motor ainda responde; instalação interrompida.')
        installed=True
        for rel,b in candidate.items():
            write(LIVE/rel,b,manifest[rel]['mode'] if manifest[rel] else 0o600)
        supervisor('start')
        context_reload_requested=reload_context_worker(context_was_active)
        api('/health',False)
        status=wait_context_worker() if context_reload_requested else api('/api/publisher/status')
        gemini_status=api('/api/publisher/gemini')
        if not isinstance(gemini_status,dict) or 'configured' not in gemini_status:
            raise RuntimeError('Smoke autenticado de Gemini inválido.')
        if not isinstance(api('/api/clip-series').get('series'),list):raise RuntimeError('Histórico inválido.')
        if not isinstance(status.get('clips'),list) or not isinstance(status.get('counts'),dict):
            raise RuntimeError('Resposta da Central inválida.')
        print('PUBLISHER_UI_OK',json.dumps(status['counts'],ensure_ascii=False))
        print('Abra novamente o aplicativo e escolha Publicações no menu.')
    except BaseException:
        if installed:
            # Never restore files under an active capture. Stop uses the existing guard.
            try:supervisor('stop')
            except Exception:
                print('Restauração automática bloqueada por motor ativo. Backup preservado:',backup,file=sys.stderr)
                raise
            restore(backup,manifest)
        if stopped:
            supervisor('start')
        print('Instalação interrompida; backup:',backup,file=sys.stderr)
        raise

if __name__=='__main__':
    try:main()
    except Exception as e:
        print('BLOQUEADO:',str(e) if isinstance(e,RuntimeError) else type(e).__name__,file=sys.stderr)
        sys.exit(1)
