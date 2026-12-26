"""Local-only stable share aliases for finished Machine of Cuts MP4s."""
import hashlib, json, re, os, uuid
from pathlib import Path
from .studio_store import Studio
from .studio_vod import directory, VISUAL_VERSION

def share_id(pid,index,version,recipe=None):
    if not re.fullmatch(r'[a-f0-9]{32}',str(pid)) or type(index) is not int or index not in (1,2,3,4,5):
        raise ValueError('Clipe inválido')
    version=str(version or 1)
    if version not in ('1','2','3'):
        raise ValueError('Versão inválida')
    suffix='' if version!='3' else ':'+str(recipe)
    if version=='3' and not re.fullmatch(r'[a-f0-9]{12}',str(recipe)):raise ValueError('Receita inválida')
    return hashlib.sha256(f'cortalive-machine-share:{pid}:{index}:{version}{suffix}'.encode()).hexdigest()[:32]

def payload(pid,result):
    version=result.get('visual_version') or 1
    return dict(result,clips=[dict(c,share_id=share_id(pid,c['index'],version,result.get('recipe')))
               for c in result.get('clips',[]) if type(c.get('index')) is int and c['index'] in (1,2,3,4,5)])

def _export_alias(pid, revision, size, stamp):
    return hashlib.sha256(f'cortalive-studio-export:{pid}:{revision}:{size}:{stamp}'.encode()).hexdigest()[:32]

def record_export(studio,pid,revision,output):
    folder=studio.folder(pid);output=Path(output)
    if output!=folder/'Studio.mp4' or output.is_symlink() or folder.is_symlink() or not output.is_file():raise ValueError('Exportação indisponível')
    stat=output.stat()
    if stat.st_size<=0:raise ValueError('Exportação vazia')
    alias=_export_alias(pid,revision,stat.st_size,stat.st_mtime_ns)
    manifest=folder/'studio-export.json';tmp=folder/('studio-export-'+uuid.uuid4().hex+'.tmp')
    try:
        with tmp.open('x') as f:
            json.dump({'revision':revision,'bytes':stat.st_size,'mtime_ns':stat.st_mtime_ns,'share_id':alias},f);f.flush();os.fsync(f.fileno())
        tmp.replace(manifest)
    finally:tmp.unlink(missing_ok=True)
    return alias

def export_info(studio,pid):
    folder=studio.folder(pid);manifest=folder/'studio-export.json';output=folder/'Studio.mp4'
    if folder.is_symlink() or manifest.is_symlink() or output.is_symlink() or not manifest.is_file() or not output.is_file():return {}
    try:
        data=json.loads(manifest.read_text());st=output.stat();rev=data['revision']
        if type(rev) is not int or data['bytes']!=st.st_size or data['mtime_ns']!=st.st_mtime_ns:return {}
        if data['share_id']!=_export_alias(pid,rev,st.st_size,st.st_mtime_ns):return {}
        return {'revision':rev,'share_id':data['share_id'],'download':True}
    except (OSError,ValueError,TypeError,KeyError):return {}

def resolve(data,alias):
    if not re.fullmatch(r'[a-f0-9]{32}',str(alias)):return None
    studio=Studio(data)
    if not studio.root.is_dir() or studio.root.is_symlink():return None
    # No user-controlled URL or pathname: only stored, finished Machine outputs.
    for folder in studio.root.iterdir():
        if not re.fullmatch(r'[a-f0-9]{32}',folder.name) or folder.is_symlink() or not folder.is_dir():continue
        info=export_info(studio,folder.name)
        if info.get('share_id')==alias:return folder/'Studio.mp4'
        manifest=folder/'project.json'
        if not manifest.is_file() or manifest.is_symlink():continue
        try:
            p=json.loads(manifest.read_text())
            if p.get('id')!=folder.name or p.get('title')!='Máquina de cortes':continue
            candidates=[(2,None),(1,None)]
            for output in folder.glob('cortes-de-video-visual-v3-*'):
                recipe=output.name.rsplit('-',1)[-1]
                if re.fullmatch('[a-f0-9]{12}',recipe):candidates.append((3,recipe))
            for version,recipe in candidates:
                output_dir=directory(studio,folder.name,version=version,recipe=recipe)
                if output_dir.is_symlink() or not output_dir.is_dir():continue
                meta=output_dir/'cortes.json'
                if meta.is_symlink() or not meta.is_file():continue
                result=json.loads(meta.read_text())
                if str(result.get('visual_version') or 1)!=str(version) or (version==3 and result.get('recipe')!=recipe):continue
                for clip in result.get('clips',[]):
                    i=clip.get('index')
                    if type(i) is not int or i not in (1,2,3,4,5):continue
                    if share_id(folder.name,i,version,recipe)!=alias:continue
                    video=output_dir/f'corte-{i}.mp4'
                    if video.is_file() and not video.is_symlink() and video.stat().st_size>0:return video
        except (OSError,ValueError,TypeError,AttributeError,KeyError):continue
    return None
