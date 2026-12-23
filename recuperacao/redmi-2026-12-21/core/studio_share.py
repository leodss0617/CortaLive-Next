"""Local-only stable share aliases for finished Machine of Cuts MP4s."""
import hashlib, json, re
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

def resolve(data,alias):
    if not re.fullmatch(r'[a-f0-9]{32}',str(alias)):return None
    studio=Studio(data)
    if not studio.root.is_dir() or studio.root.is_symlink():return None
    # No user-controlled URL or pathname: only stored, finished Machine outputs.
    for folder in studio.root.iterdir():
        if not re.fullmatch(r'[a-f0-9]{32}',folder.name) or folder.is_symlink() or not folder.is_dir():continue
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
