from pathlib import Path
from threading import RLock
from uuid import uuid4
import json, math, os, re, shutil, subprocess
from .studio_fx import music_fades, style_fields
from .studio_speed import scene_length, speed_fields
from .studio_canvas import scene_frame_fields, DEFAULT_FORMAT, DEFAULT_RESOLUTION, canvas_fields, position_fields

class Conflict(ValueError):
    pass

LOCK=RLock()
MAX_MEDIA=512*1024**2
MAX_PROJECT=2*1024**3
MAX_STUDIO=6*1024**3
MAX_PROJECTS=60
MAX_DURATION=600
EXT={'mp4','mov','m4a','mp3','aac','wav','ogg','opus','webm','mkv','jpg','jpeg','png','webp'}

def ident(value):
    if not isinstance(value,str) or not re.fullmatch('[a-f0-9]{32}',value):
        raise ValueError('Identificador inválido')
    return value

def num(value):
    if type(value) not in (float,int) or not math.isfinite(value):
        raise ValueError('Tempo ou volume inválido')
    return value

def probe(path):
    try:
        raw=subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration:stream=codec_type,width,height',
                                     '-of','json',str(path)],stderr=subprocess.DEVNULL,timeout=12)
        obj=json.loads(raw)
        stream=next((s for s in obj.get('streams',[]) if s.get('codec_type')=='video'),None)
        audio=any(s.get('codec_type')=='audio' for s in obj.get('streams',[]))
        sec=float(obj.get('format',{}).get('duration',0))
        if stream:
            if not 0<stream.get('width',0)<=8192 or not 0<stream.get('height',0)<=8192:
                raise ValueError('Dimensões incompatíveis')
            image=path.suffix.lower() in ('.jpg','.jpeg','.png','.webp') and sec==0 and not audio
            kind='image' if image else 'video'
            if image:sec=0
        elif audio:kind='audio'
        else:raise ValueError('Arquivo sem imagem ou áudio')
        if kind!='image' and (not math.isfinite(sec) or not 0<sec<=1800):
            raise ValueError('Arquivo com duração incompatível')
        return {'kind':kind,'duration':round(sec,3),'audio':audio,'width':stream.get('width',0) if stream else 0,'height':stream.get('height',0) if stream else 0}
    except (subprocess.SubprocessError,OSError,TypeError,KeyError) as e:
        raise ValueError('O Studio não conseguiu abrir esta mídia') from e

class Studio:
    def __init__(self, data, *, reserve=12*1024**3, inspect=probe):
        self.root=Path(data)/'studio'
        self.reserve=reserve
        self.inspect=inspect

    def folder(self,pid):
        return self.root/ident(pid)

    def get(self,pid):
        with LOCK:
            p=json.loads((self.folder(pid)/'project.json').read_text())
            p.setdefault('format',DEFAULT_FORMAT)
            p.setdefault('resolution',DEFAULT_RESOLUTION)
            return p

    def list(self):
        with LOCK:
            dirs=[p for p in self.root.glob('*/project.json') if re.fullmatch('[a-f0-9]{32}',p.parent.name)]
            return [self.get(p.parent.name) for p in sorted(dirs,key=lambda p:p.stat().st_mtime,reverse=True)]

    def delete_draft(self,pid):
        """Hide the draft atomically; keep imports, finished videos and originals."""
        with LOCK:
            folder=self.folder(pid)
            project=folder/'project.json'
            marker=folder/'project.deleted.json'
            if folder.is_symlink() or project.is_symlink() or not project.is_file() or marker.is_symlink():
                raise FileNotFoundError('Rascunho não encontrado')
            if marker.exists():raise Conflict('Há uma versão arquivada para este rascunho')
            project.replace(marker)
            return {'deleted':True,'id':pid}

    def archived_result(self,pid):
        with LOCK:
            folder=self.folder(pid)
            marker=folder/'project.deleted.json'
            result=folder/'Studio.mp4'
            if folder.is_symlink() or marker.is_symlink() or not marker.is_file() or result.is_symlink() or not result.is_file():
                raise FileNotFoundError('Vídeo exportado não encontrado')
            return result

    def _write(self,project):
        p=self.folder(project['id'])/'project.json'
        temp=p.with_suffix('.next')
        with temp.open('w',encoding='utf-8') as f:
            json.dump(project,f,ensure_ascii=False,allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
        temp.replace(p)
        return project

    def create(self,title,source=None):
        with LOCK:
            if len(self.list())>=MAX_PROJECTS:raise ValueError('Limite de projetos do Studio atingido')
            p={'id':uuid4().hex,'title':str(title).strip()[:100] or 'Projeto sem título','revision':0,'media':[],'timeline':[],'layers':[],'music':None,'voice':1}
            p.update(canvas_fields(DEFAULT_FORMAT,DEFAULT_RESOLUTION))
            self.folder(p['id']).mkdir(parents=True,mode=0o700)
            try:
                self._write(p)
                if source is not None:
                    source=Path(source)
                    with source.open('rb') as f:
                        p=self.ingest(p['id'],f,os.fstat(f.fileno()).st_size,source.name)
                    first=p['media'][0]
                    p=self.save(p['id'],p['revision'],[{'media':first['id'],'start':0,'end':min(MAX_DURATION,first['duration'])}],[],None)
                return p
            except Exception:
                shutil.rmtree(self.folder(p['id']))
                raise

    def ingest(self,pid,reader,count,label):
        label=Path(str(label)).name[:150]
        ext=label.rsplit('.',1)[-1].lower()
        if ext not in EXT or not 0<count<=MAX_MEDIA:
            raise ValueError('Formato inválido ou mídia acima de 512 MB')
        with LOCK:
            project=self.get(pid)
            if len(project['media'])>=50 or sum(m['bytes'] for m in project['media'])+count>MAX_PROJECT:
                raise ValueError('Limite de mídia do projeto atingido')
            used=sum(f.stat().st_size for d in self.root.iterdir() if d.is_dir() for f in d.iterdir() if f.is_file())
            if used+count>MAX_STUDIO:raise ValueError('Espaço reservado ao Studio preenchido')
            if shutil.disk_usage(self.root).free-count<self.reserve:
                raise ValueError('Espaço insuficiente para importar sem afetar as gravações')
            mid=uuid4().hex
            folder=self.folder(pid)
            path=folder/(mid+'.'+ext)
            temp=folder/(mid+'.part.'+ext)
            try:
                left=count
                with temp.open('xb') as out:
                    while left:
                        b=reader.read(min(left,1024*1024))
                        if not b:raise ValueError('A importação foi interrompida')
                        out.write(b)
                        left-=len(b)
                meta=self.inspect(temp)
                temp.replace(path)
                project['media'].append({'id':mid,'label':label,'ext':ext,'bytes':count,**meta})
                project['revision']+=1
                return self._write(project)
            except Exception:
                temp.unlink(missing_ok=True)
                path.unlink(missing_ok=True)
                raise

    def media(self,project,mid):
        ident(mid)
        entry=next((m for m in project['media'] if m['id']==mid),None)
        if entry is None:raise FileNotFoundError('Mídia não encontrada')
        return self.folder(project['id'])/(mid+'.'+entry['ext']),entry

    def save(self,pid,rev,timeline,layers,music,voice=1,*,output_format=None,resolution=None):
        with LOCK:
            p=self.get(pid)
            if type(rev) is not int or rev!=p['revision']:
                raise Conflict('O projeto mudou em outra tela. Reabra antes de editar.')
            known={m['id']:m for m in p['media']}
            def row(d,allowed):
                if not isinstance(d,dict):raise ValueError('Trecho inválido')
                m=known.get(ident(d.get('media')))
                if not m or m['kind'] not in allowed:raise ValueError('Tipo de mídia incompatível')
                a,b=map(num,(d.get('start',0),d.get('end')))
                limit=15 if m['kind']=='image' else m['duration']
                if a<0 or b>limit or b-a<.2:raise ValueError('Trecho fora da duração da mídia')
                return {'media':m['id'],'start':a,'end':b}
            if not isinstance(timeline,list) or not isinstance(layers,list) or len(timeline)>30 or len(layers)>12:
                raise ValueError('Limite de cenas ou sobreposições atingido')
            cuts=[dict(row(d,('image','video')), **style_fields(d,i==0), **scene_frame_fields(d), **speed_fields(d)) for i,d in enumerate(timeline)]
            total=sum(scene_length(d) for d in cuts)
            if total>MAX_DURATION:raise ValueError('Limite de 10 minutos no Studio')
            def timed(d,allowed):
                edit=row(d,allowed)
                at=num(d.get('at',0))
                if at<0 or at+edit['end']-edit['start']>total+.001:raise ValueError('Camada fora do vídeo')
                edit['at']=at
                return edit
            overlays=[dict(timed(d,('image','video')),**position_fields(d)) for d in layers]
            canvas=canvas_fields(p['format'] if output_format is None else output_format,
                                 p['resolution'] if resolution is None else resolution)
            soundtrack=None
            if music is not None:
                soundtrack=timed(music,('audio',))
                v=num(music.get('volume',.3))
                if not 0<=v<=1:raise ValueError('Volume inválido')
                soundtrack['volume']=v
                soundtrack.update(music_fades(dict(soundtrack, fade_in=music.get('fade_in',0), fade_out=music.get('fade_out',0))))
            if not 0<=num(voice)<=1:raise ValueError('Volume inválido')
            return self._write(dict(p,revision=rev+1,timeline=cuts,layers=overlays,music=soundtrack,voice=voice,**canvas))

