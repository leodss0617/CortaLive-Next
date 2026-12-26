import json, re, threading, mimetypes, shutil
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
from .studio_store import Studio, Conflict, ident
from .studio_export import render
from .studio_canvas import output_size

RUN=threading.Lock()
TASKS={}
VOD_TASK=None
def handle(h,data,method,path,clip_source=lambda _:None):
    global VOD_TASK
    if not h.auth():return h.out(401,{'error':'Entre no motor do CortaLive'})
    if method not in ('GET','POST'):return h.out(405,{'error':'Método indisponível'})
    if method!='GET' and (h.headers.get('X-CortaLive-Studio')!='1' or h.headers.get('Sec-Fetch-Site')=='cross-site'):
        return h.out(403,{'error':'Abra o Studio dentro do CortaLive'})
    if method=='GET' and path=='/api/studio/memes':
        from .studio_memes import payload
        return h.out(200,payload(data))
    if method=='GET' and path=='/api/studio/music-search':
        from . import studio_music_search
        return studio_music_search.handle(h)
    if method=='GET' and path=='/api/studio/trends':
        from .studio_trends import payload
        return h.out(200,payload(data))
    s=Studio(data)
    from . import studio_catalog
    if method=='GET' and path=='/api/studio/music':return h.out(200,{'tracks':studio_catalog.entries()})
    base='/api/studio/projects'
    try:
        if path in ('/api/studio/machine','/api/studio/machine/gallery'):
            if method!='POST':return h.out(405,{'error':'Use a Máquina de cortes dentro do aplicativo.'})
            from . import studio_vod as vod, studio_video_link as links
            from .studio_store import MAX_MEDIA
            from .heavy_work import heavy_work_slot, WorkUnavailable
            from . import studio_machine_options as mo
            gallery=path.endswith('/gallery')
            if gallery:
                query=parse_qs(urlsplit(h.path).query)
                options=mo.normalize({k:query[k][0] for k in mo.DEFAULT if k in query})
                if h.headers.get('Transfer-Encoding'):raise ValueError('Envio inválido')
                n=int(h.headers.get('Content-Length','0'))
                label=Path(parse_qs(urlsplit(h.path).query).get('name',[''])[0]).name
                if label.rsplit('.',1)[-1].lower() not in ('mp4','mov','webm','mkv') or not 0<n<=MAX_MEDIA:
                    raise ValueError('Escolha um vídeo MP4, MOV, WebM ou MKV de até 512 MB.')
            else:
                params=h.body()
                raw=params.get('url');options=mo.normalize(params.get('options'))
                links.parse_link(raw)
            if not RUN.acquire(blocking=False):return h.out(409,{'error':'O Studio já está processando outro vídeo.'})
            key=None
            try:
                project=s.create('Máquina de cortes')
                key=project['id']
                task=VOD_TASK={'state':'importing','project':key}
                def checked(meta):
                    if meta['kind']!='video' or not meta['audio']:raise ValueError('Escolha um vídeo com áudio.')
                    if not 10<=meta['duration']<=vod.MAX_SECONDS:raise ValueError('Escolha um vídeo de 10 segundos a 30 minutos.')
                uploaded=None
                if gallery:
                    h.connection.settimeout(30)
                    try:uploaded=s.ingest(key,h.rfile,n,label)
                    finally:h.connection.settimeout(None)
                    checked(uploaded['media'][0])
                    task.update(state='analyzing')
                def vod_job():
                    try:
                        ready=uploaded
                        if ready is None:
                            with links.fetch_video(raw,Path(data),s.reserve) as source:
                                checked(s.inspect(source))
                                with source.open('rb') as body:
                                    ready=s.ingest(key,body,source.stat().st_size,source.name)
                        task.update(state='analyzing')
                        with heavy_work_slot(Path(data)/'heavy-work.lock',min_available_kb=650*1024):
                            vod.generate(s,ready,ready['media'][0]['id'],lambda state,index:task.update(state=state,index=index),options=options)
                        task.update(state='done')
                    except WorkUnavailable:
                        task.update(state='error',error='O motor está ocupado. Tente de novo quando estiver livre.')
                    except ValueError as e:
                        task.update(state='error',error=str(e))
                    except Exception:
                        task.update(state='error',error='Não foi possível processar este vídeo.')
                    finally:RUN.release()
                threading.Thread(target=vod_job,daemon=True).start()
            except Exception:
                if gallery and key is not None:
                    try:s.delete_draft(key)
                    except (OSError,ValueError,Conflict):pass
                RUN.release()
                raise
            return h.out(202,dict(task))
        if path==base:
            if method=='GET':return h.out(200,{'projects':s.list()})
            return h.out(201,s.create(h.body().get('title','')))
        if method=='POST' and re.fullmatch(base+r'/from/[a-f0-9]{32}',path):
            record=clip_source(path.rsplit('/',1)[-1])
            if record is None:return h.out(404,{'error':'Clipe indisponível'})
            source,title=record
            return h.out(201,s.create(title,source))
        m=re.fullmatch(base+r'/([a-f0-9]{32})(?:/(delete|media|save|export|result|assist|music|preview|preview-result|highlights)(?:/([a-f0-9]{32}))?)?',path)
        if not m:return h.out(404,{'error':'Função do Studio não encontrada'})
        pid,op,mid=m.groups()
        if op=='delete':
            if method!='POST' or mid:return h.out(405,{'error':'Ação não disponível'})
            if not RUN.acquire(blocking=False):return h.out(409,{'error':'Aguarde a prévia ou exportação terminar'})
            try:return h.out(200,s.delete_draft(pid))
            finally:RUN.release()
        try:project=s.get(pid)
        except FileNotFoundError:
            if op=='result' and method=='GET' and not mid:return h.servefile(s.archived_result(pid),'video/mp4')
            raise
        if not op and method=='GET':return h.out(200,project)
        if op=='highlights' and method=='POST' and not mid:
            from . import studio_vod as vod
            from .heavy_work import heavy_work_slot,WorkUnavailable
            if project.get('title')!='Máquina de cortes' or len(project.get('media',[]))!=1:
                return h.out(409,{'error':'Escolha um vídeo na Máquina de cortes.'})
            media=project['media'][0]
            if media['kind']!='video' or not media['audio'] or not 10<=media['duration']<=vod.MAX_SECONDS:
                raise ValueError('Escolha um vídeo com áudio, de 10 segundos a 30 minutos.')
            from . import studio_machine_options as mo
            options=mo.normalize(h.body().get('options'))
            cached=vod.existing(s,pid,current_only=True,recipe=mo.recipe(options))
            if cached:
                from . import studio_share
                if not RUN.acquire(blocking=False):return h.out(409,{'error':'O Studio já está processando outro vídeo.'})
                try:
                    vod.activate(s,pid,cached['recipe'])
                    VOD_TASK={'state':'done','project':pid}
                    return h.out(200,dict(studio_share.payload(pid,cached),project=pid,state='done'))
                finally:RUN.release()
            if not RUN.acquire(blocking=False):return h.out(409,{'error':'O Studio já está processando outro vídeo.'})
            task=VOD_TASK={'state':'analyzing','project':pid}
            def retry():
                try:
                    with heavy_work_slot(Path(data)/'heavy-work.lock',min_available_kb=650*1024):
                        vod.generate(s,project,media['id'],lambda state,index:task.update(state=state,index=index),options=options)
                    task.update(state='done')
                except WorkUnavailable:
                    task.update(state='error',error='O motor está ocupado. Tente de novo quando estiver livre.')
                except ValueError as e:
                    task.update(state='error',error=str(e))
                except Exception:
                    task.update(state='error',error='Não foi possível renderizar este vídeo.')
                finally:RUN.release()
            try:threading.Thread(target=retry,daemon=True).start()
            except Exception:
                RUN.release()
                raise
            return h.out(202,dict(task))

        if op=='highlights' and method=='GET' and not mid:
            from . import studio_vod as vod
            query=parse_qs(urlsplit(h.path).query)
            index=query.get('clip',[None])[0]
            result=vod.existing(s,pid)
            if index is not None:
                version=query.get('v',[None])[0];recipe=query.get('recipe',[None])[0]
                if version in ('1','2','3'):result=vod.existing(s,pid,version=int(version),recipe=recipe)
                if index not in ('1','2','3','4','5') or not result or not any(str(c['index'])==index for c in result['clips']):
                    return h.out(404,{'error':'Clipe ainda não disponível'})
                return h.servefile(vod.output_file(s,pid,result,index),'video/mp4')
            task=VOD_TASK
            if task and task.get('project')==pid and task.get('state') not in ('done','idle'):
                if task.get('state')=='error' and result:
                    from . import studio_share
                    return h.out(200,dict(studio_share.payload(pid,result),state='done',warning=task.get('error')))
                return h.out(200,dict(task))
            if result:
                from . import studio_share
                return h.out(200,dict(studio_share.payload(pid,result),state='done'))
            return h.out(200,dict(task) if task and task.get('project')==pid else {'state':'idle'})

        if op=='media' and method=='GET' and mid:
            p,meta=s.media(project,mid)
            return h.servefile(p,mimetypes.guess_type(p.name)[0] or 'application/octet-stream')
        if op=='media' and method=='POST' and not mid:
            if h.headers.get('Transfer-Encoding'):raise ValueError('Envio inválido')
            n=int(h.headers.get('Content-Length','0'))
            label=parse_qs(urlsplit(h.path).query).get('name',[''])[0]
            h.connection.settimeout(30)
            try:return h.out(201,s.ingest(pid,h.rfile,n,label))
            finally:h.connection.settimeout(None)
        if op=='music' and method=='POST' and not mid:
            return h.out(201,studio_catalog.import_track(s,pid,h.body().get('id')))
        if op=='save' and method=='POST' and not mid:
            b=h.body()
            return h.out(200,s.save(pid,b.get('revision'),b.get('timeline'),b.get('layers'),b.get('music'),b.get('voice',1),
                                    output_format=b.get('format'),resolution=b.get('resolution')))
        preview=op in ('preview','preview-result')
        output=s.folder(pid)/('Previa.mp4' if preview else 'Studio.mp4')
        key=(str(s.root),pid,preview)
        if op in ('result','preview-result') and method=='GET' and not mid:return h.servefile(output,'video/mp4')
        if op in ('export','preview') and method=='GET' and not mid:
            from . import studio_share
            info=studio_share.export_info(s,pid) if not preview else {}
            return h.out(200,TASKS.get(key,{'state':'idle','progress':0,'download':output.is_file(),**info}))
        if op in ('export','preview') and method=='POST' and not mid:
            if not project['timeline']:raise ValueError('Adicione uma cena primeiro')
            size=output_size(project,preview=preview)
            if not RUN.acquire(blocking=False):return h.out(409,{'error':'Já tem uma exportação em andamento'})
            # A draft can be removed after the route's initial lookup but before
            # acquiring the same gate used by deletion. Recheck under the gate.
            try:
                project=s.get(pid)
                if not project['timeline']:raise ValueError('Adicione uma cena primeiro')
                size=output_size(project,preview=preview)
            except Exception:
                RUN.release()
                raise
            TASKS[key]={'state':'running','progress':0,'revision':project['revision'],'width':size[0],'height':size[1]}
            def job():
                try:
                    from .heavy_work import heavy_work_slot,WorkUnavailable
                    with heavy_work_slot(Path(data)/'heavy-work.lock',min_available_kb=650*1024):
                        render(s,project,output,size=size,on_progress=lambda p:TASKS[key].update(progress=p))
                    if not preview:
                        from . import studio_share
                        TASKS[key]['share_id']=studio_share.record_export(s,pid,project['revision'],output)
                    TASKS[key].update(state='done',download=True)
                except Exception as e:
                    msg=str(e).splitlines()[0]
                    TASKS[key].update(state='error',error=msg if isinstance(e,ValueError) else ('O motor está ocupado ou com pouca memória. Tente novamente.' if isinstance(e,BlockingIOError) else 'Não foi possível concluir a exportação'),download=output.is_file())
                finally:RUN.release()
            try:threading.Thread(target=job,daemon=True).start()
            except Exception:
                RUN.release()
                raise
            return h.out(202,dict(TASKS[key],state='running'))
        if op=='assist' and method=='GET' and not mid:
            from .studio_assist import suggest
            from .heavy_work import heavy_work_slot,WorkUnavailable
            try:
                with heavy_work_slot(Path(data)/'heavy-work.lock',min_available_kb=650*1024):
                    suggestions=suggest(project,s)
            except WorkUnavailable:
                suggestions=suggest(project)
            return h.out(200,{'suggestions':suggestions})
        return h.out(405,{'error':'Ação não disponível'})
    except FileNotFoundError:return h.out(404,{'error':'Projeto ou mídia não encontrado'})
    except Conflict as e:return h.out(409,{'error':str(e)})
    except ValueError as e:return h.out(400,{'error':str(e)})
    except TimeoutError:
        h.close_connection=True
        return h.out(408,{'error':'A transferência demorou demais'})
    except OSError:return h.out(503,{'error':'Falha de armazenamento do Studio'})

def from_engine(engine, cid):
    ident(cid)
    def media(folder,name):
        if not isinstance(name,str) or Path(name).name!=name:return None
        path=folder/name
        if folder.is_symlink() or path.parent!=folder or not path.is_file() or path.is_symlink():return None
        return path
    row=engine.qry("SELECT * FROM clips WHERE id=? AND coalesce(source_platform,'')<>'hybrid'",(cid,),True)
    if row:
        path=media(engine.DATA/'clips',row['filename'])
        return (path,row.get('title') or 'Clipe do CortaLive') if path else None
    edit=engine.qry("SELECT c.title FROM clip_edits e JOIN clips c ON c.id=e.parent_id WHERE e.id=? AND e.state='done'",(cid,),True)
    if edit:
        path=media(engine.DATA/'edits',cid+'.mp4')
        return (path,(edit.get('title') or 'Clipe')+' · versão editada') if path else None
    from . import studio_share
    path=studio_share.resolve(engine.DATA,cid)
    return (path,'Clipe da Máquina de cortes') if path else None
