"""Clip queue diagnostics: bounded, read-only summaries and explicit safe retry."""
import json
import math
import re
import stat
from pathlib import Path

from . import context_v27, render_queue_v28 as q
from .clip_reedit import EXTENSIONS, EditSourceUnavailable
from publisher_local.export_registry import clip_deleted

_ID = re.compile(r'^[a-f0-9]{32}$')
_FINISHED = frozenset({'DONE', 'STOPPED', 'FAILED'})
_MISSING = 'A gravação original necessária não está mais disponível neste motor.'
_BUSY = 'Essa tarefa já está em andamento ou mudou de estado.'
_BLOCK = 'Só é possível tentar de novo quando o trecho original estiver preservado.'
_LIMIT = 16

def _valid(value):
    return isinstance(value, str) and _ID.fullmatch(value) is not None

def _session(engine, job_id):
    session = engine.DATA/'sessions'/job_id
    if session.is_symlink():
        raise ValueError(_BLOCK)
    return session.resolve()

def _segment(session, value):
    p=Path(value)
    if not p.is_absolute() or p.is_symlink():
        return None
    try:
        s=p.stat()
        resolved=p.resolve(strict=True)
        if not (stat.S_ISREG(s.st_mode) and s.st_size>0 and p==resolved and resolved.is_relative_to(session)):
            return None
        return resolved
    except OSError:
        return None

def _manual_plan(engine, mark):
    if not _valid(mark.get('job_id')):return None
    try:
        source=_session(engine,mark['job_id'])
        file=source/'capture-timeline.json'
        if file.is_symlink() or file.stat().st_size>4*1024*1024:return None
        timeline=json.loads(file.read_bytes())
        if not isinstance(timeline,list) or len(timeline)>20000:return None
        records=[]
        for item in timeline:
            p=Path(item['path']);duration=float(item['dur'])
            if not p.is_absolute() or not p.is_relative_to(source) or not math.isfinite(duration) or duration<=0:
                return None
            records.append({'path':str(p),'dur':duration,'connection':item.get('connection')})
        total=sum(x['dur'] for x in records)
        anchor=float(mark['offset'])
        if not math.isfinite(anchor) or not 0<=anchor<=total:return None
        result=context_v27.clip_slice(records,anchor,total,context_v27.BASE_HALF)
        if not result or result[2]<45:return None
        files,offset,seconds=result
        chosen=tuple(_segment(source,p) for p in files)
        if not all(chosen) or len(chosen)!=len(set(chosen)):return None
        by_path={row['path']:row.get('connection') for row in records}
        connections={p.parent for p in chosen}
        if len(connections)!=1:return None
        connection=chosen[0].parent.name
        if not re.fullmatch(r'connection_[0-9]+',connection):return None
        indices=[]
        for p in chosen:
            match=re.fullmatch(r'seg_(\d+)\.ts',p.name)
            if p.parent.parent!=source or by_path[str(p)]!=connection or not match:return None
            indices.append(int(match[1]))
        if indices!=list(range(indices[0],indices[0]+len(indices))):return None
        return chosen,offset,seconds
    except (OSError,KeyError,TypeError,ValueError,OverflowError):
        return None

def _edited_window(engine,row):
    try:
        return (engine.edition_window(row['parent_id'],row['mode'])
                if row['mode'] in EXTENSIONS else engine.original_window(row['parent_id']))
    except EditSourceUnavailable:
        return None

def _existing_output(engine,kind,ident):
    path=engine.DATA/('edits' if kind=='edit' else 'clips')/(ident+'.mp4')
    return path.is_symlink() or path.exists() or bool(engine.qry('SELECT id FROM clips WHERE id=?',(ident,),True))

def _failure_details(engine, kind, row):
    if kind=='manual':
        parent=engine.qry('SELECT state FROM jobs WHERE id=?',(row['job_id'],),True)
        if not parent or parent['state'] not in _FINISHED:
            return 'waiting','A captura ainda não terminou; a nova tentativa ficará disponível após finalizar.',False
        if not _manual_plan(engine,row):
            return 'missing_source','A gravação não contém 45 segundos contínuos para esta marcação.',False
    elif not _edited_window(engine,row):
        return 'missing_source',_MISSING,False
    if _existing_output(engine,kind,row['id']) or clip_deleted(engine.DATA,row.get('parent_id') or row['id']):
        return 'failed','Já existe um arquivo para esta tarefa ou o clipe foi removido.',False
    return 'failed','O motor não conseguiu concluir este corte. A gravação permite tentar novamente.',True

def _phase(note,progress):
    note=note.casefold() if isinstance(note,str) else ''
    if any(x in note for x in ('aguardando contexto','análise gemini','desfecho contextual','analisando','transcrevendo','extraindo áudio')):
        return 'analysis','Analisando o áudio, a cena ou o contexto.'
    if any(x in note for x in ('retentativa','aguardando','recursos','lock')):
        return 'waiting','Aguardando recursos ou outra tarefa do motor.'
    if progress>=60 or any(x in note for x in ('codificando','exportando','verificando qualidade','salvando')):
        return 'rendering','Gerando e conferindo o vídeo.'
    return 'rendering','Preparando os blocos da gravação para gerar o vídeo.'

def _entry(kind, ident, jid, state, message, progress=None, can_retry=False):
    return {'kind':kind,'id':ident,'job_id':jid,'state':state,'message':message,
            'progress':progress,'can_retry':can_retry,'retry_job_id':jid if can_retry else None}

def status(engine):
    online=q._engine is engine and not getattr(engine,'worker_only',lambda:False)()
    if not online:return {'tasks':[],'engine_online':False}
    state=q.diagnostic_queue()
    tasks=[]; seen=set()
    for row,is_current in state['tasks']:
        kind,ident,jid=row.get('kind'),row.get('task_id'),row.get('job_id')
        if kind not in ('manual','edit','auto') or not _valid(jid):continue
        ident=ident if _valid(ident) else None
        pct=max(0,min(100,row.get('progress',0))) if isinstance(row.get('progress',0),int) else 0
        stage,msg=_phase(row.get('note'),pct) if is_current else ('queued','Na fila para gerar o vídeo.')
        key=(kind,ident,jid);seen.add(key)
        tasks.append(_entry(kind,ident,jid,stage,msg,pct if is_current else None))
    for kind,rows in (
        ('manual',engine.qry("SELECT id,job_id,offset,status FROM marks WHERE status IN ('pending','rendering','error') ORDER BY created DESC LIMIT ?",(_LIMIT,))),
        ('edit',engine.qry("SELECT id,job_id,parent_id,mode,state AS status FROM clip_edits WHERE state IN ('pending','rendering','error') ORDER BY updated DESC LIMIT ?",(_LIMIT,)))):
        for row in rows:
            ident,jid=row.get('id'),row.get('job_id')
            if not _valid(ident) or not _valid(jid) or (kind,ident,jid) in seen:continue
            seen.add((kind,ident,jid))
            if row['status']=='error':
                stage,msg,allow=_failure_details(engine,kind,row)
            elif row['status']=='pending' and kind=='manual':
                parent=engine.qry('SELECT state FROM jobs WHERE id=?',(jid,),True)
                if parent and parent['state'] in _FINISHED and not _manual_plan(engine,row):
                    stage,msg,allow='missing_source','Não há trecho contínuo suficiente nesta gravação para a marcação.',False
                else:
                    stage,msg,allow='waiting','Aguardando o trecho de gravação necessário para a marcação.',False
            else:
                stage,msg,allow='queued','Aguardando o motor retomar a tarefa.',False
            tasks.append(_entry(kind,ident,jid,stage,msg,None,allow))
    last=state['last']
    ident,jid=last.get('clip_id'),last.get('job_id')
    if last.get('kind')=='auto' and last.get('state')=='failed' and _valid(ident) and _valid(jid) and ('auto',ident,jid) not in seen:
        record=q.auto_retry_candidate(engine,jid,ident)
        if record and not _existing_output(engine,'auto',ident) and not clip_deleted(engine.DATA,ident):
            tasks.append(_entry('auto',ident,jid,'failed','Este corte falhou, mas a gravação original está preservada.',None,True))
        else:
            tasks.append(_entry('auto',ident,jid,'missing_source','Não foi possível confirmar os mesmos arquivos originais. A nova tentativa foi bloqueada.'))
    return {'tasks':tasks[:40],'engine_online':online}

def retry(engine,kind,ident):
    if not isinstance(kind,str) or kind not in ('manual','edit','auto') or not _valid(ident):
        raise ValueError('Tarefa de corte inválida.')
    if q._engine is not engine or getattr(engine,'worker_only',lambda:False)():
        raise RuntimeError('Motor de cortes indisponível neste endereço.')
    if kind=='auto':
        last=q.diagnostic_queue()['last']
        jid=last.get('job_id')
        if not _valid(jid) or last.get('kind')!='auto' or last.get('state')!='failed' or last.get('clip_id')!=ident:
            raise ValueError(_BUSY)
        task=q.auto_retry_candidate(engine,jid,ident)
        if not task or _existing_output(engine,kind,ident) or clip_deleted(engine.DATA,ident):
            raise ValueError(_BLOCK)
        if not q.enqueue_verified_auto_retry(engine,jid,ident):raise ValueError(_BUSY)
    elif kind=='manual':
        row=engine.qry("SELECT id,job_id,offset,status FROM marks WHERE id=? AND status='error'",(ident,),True)
        if not row or not _valid(row.get('job_id')):raise ValueError(_BUSY)
        _,msg,allow=_failure_details(engine,kind,row)
        if not allow:raise ValueError(msg)
        plan=_manual_plan(engine,row)
        if not plan:raise ValueError(_BLOCK)
        files,offset,seconds=plan
        jid=row['job_id']
        def reset():
            if not engine.exe("""UPDATE marks SET status='pending',note='Nova tentativa solicitada'
                                  WHERE id=? AND status='error' AND EXISTS
                                  (SELECT 1 FROM jobs WHERE id=? AND state IN ('DONE','STOPPED','FAILED'))""",(ident,jid)):
                raise ValueError(_BUSY)
        if not q._enqueue(0,'manual:'+ident,('manual',jid,ident,files,offset,seconds,99),reset):
            raise ValueError(_BUSY)
    else:
        row=engine.qry("SELECT id,job_id,parent_id,mode FROM clip_edits WHERE id=? AND state='error'",(ident,),True)
        if not row or not _valid(row.get('parent_id')) or not _valid(row.get('job_id')):
            raise ValueError(_BUSY)
        _,msg,allow=_failure_details(engine,kind,row)
        if not allow:raise ValueError(msg)
        window=_edited_window(engine,row)
        if not window:raise ValueError(_BLOCK)
        manifest,files=window
        from .clip_variants import MODES,SQL_MODES
        kind='variant' if row['mode'] in MODES else 'edit'
        def reset():
            import time
            manual_guard=("" if kind=='variant' else f"""
                  AND NOT EXISTS (SELECT 1 FROM clip_edits WHERE parent_id=? AND state IN ('pending','rendering') AND mode NOT IN {SQL_MODES})
                  AND (SELECT count(*) FROM clip_edits WHERE state IN ('pending','rendering') AND mode NOT IN {SQL_MODES})<3""")
            params=(time.time(),ident,row['parent_id'])
            if not engine.exe("""UPDATE clip_edits SET state='pending',error='',attempts=0,updated=?
                  WHERE id=? AND state='error' AND EXISTS (SELECT 1 FROM clips WHERE id=?)"""+manual_guard,
                  params if kind=='variant' else params+(row['parent_id'],)):
                raise ValueError(_BUSY)
        task=(kind,row['job_id'],ident,tuple(files),manifest['offset'],manifest['duration'],0)
        if not q._enqueue(20 if kind=='variant' else 5,q._task_key(task),task,reset):
            raise ValueError(_BUSY)
        kind='edit'
    return {'queued':True,'kind':kind,'id':ident}
