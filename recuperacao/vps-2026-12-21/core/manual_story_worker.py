"""Durable adapter between the isolated manual planner and existing render queue."""
from __future__ import annotations
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
import hashlib,json,os,time,stat
from . import manual_story as m

WAIT='Aguardando o desfecho da marcação; o áudio sozinho não encerra o assunto'

def enabled(data):
    p=Path(data)/'vps-manual-story.enabled'
    return p.is_file() and not p.is_symlink()

def ensure_schema(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS manual_story_work (
        mark_id TEXT PRIMARY KEY, root_id TEXT NOT NULL, parent_id TEXT,
        part INTEGER NOT NULL CHECK(part BETWEEN 1 AND 6), connection TEXT,
        start REAL, checked REAL NOT NULL DEFAULT 0, plan_json TEXT,
        end_state TEXT, end_at REAL)""")

def _load(row):
    d=json.loads(row['plan_json'])
    d['files']=tuple(Path(p) for p in d['files'])
    return m.Window(**d)

def _store(e,jid,mark,w):
    ident=mark['id']
    with e.LOCK,closing(e.db()) as c,c:
        found=c.execute("SELECT status FROM marks WHERE job_id=? AND id=?",(jid,ident)).fetchone()
        if not found or found['status']!='pending':raise LookupError('mark ceased waiting')
        existing=c.execute('SELECT part,connection FROM manual_story_work WHERE mark_id=?',(ident,)).fetchone()
        payload=asdict(w);payload['files']=[str(p) for p in w.files]
        payload=json.dumps(payload,separators=(',',':'),allow_nan=False)
        if existing:
            if existing['connection']!=w.connection or existing['part']!=w.part:raise LookupError('changed capture')
            c.execute('UPDATE manual_story_work SET plan_json=? WHERE mark_id=?',(payload,ident))
        else:
            c.execute("""INSERT INTO manual_story_work(mark_id,root_id,part,connection,start,plan_json)
                         VALUES(?,?,1,?,?,?)""",(ident,ident,w.connection,w.left,payload))

def pending_window(e,jid,mark,segments,final):
    ident=mark['id']
    row=e.qry('SELECT * FROM manual_story_work WHERE mark_id=?',(ident,),True)
    if row and row['end_state'] and row['plan_json']:
        return _load(row)
    if final:
        status=e.qry('SELECT state FROM jobs WHERE id=?',(jid,),True)
        final=bool(status and status['state'] in ('DONE','STOPPED'))
    return m.plan(segments,float(mark['offset']),checked=row['checked'] if row else 0.,
                  final=final,part=row['part'] if row else 1,left=row['start'] if row else None,
                  connection=row['connection'] if row else None)

def schedule(e,jid,mark,segments,final,enqueue):
    ident=mark['id']
    try:
        w=pending_window(e,jid,mark,segments,final)
        if w is None:
            j=e.qry('SELECT state FROM jobs WHERE id=?',(jid,),True) if final else None
            row=e.qry('SELECT part,connection FROM manual_story_work WHERE mark_id=?',(ident,),True)
            groups,total=m._groups(segments)
            anchor=float(mark['offset'])
            current=next((g for g in groups if g[0]<=anchor<g[1]),None)
            broken=bool(current and row and row['part']>1 and current[2]!=row['connection'])
            expired=total-anchor>m.MAX_STORY_SECONDS+m.LOOKAHEAD+60.
            if (j and j['state'] in ('DONE','STOPPED')) or broken or expired:
                e.exe("""UPDATE marks SET status='error',note=? WHERE id=? AND status='pending'""",
                      ('Não há gravação contínua suficiente para esta parte; desfecho não confirmado',ident))
            else:
                e.exe("UPDATE marks SET note=? WHERE id=? AND status='pending' AND note<>?",
                      (WAIT,ident,WAIT))
            return False
        return enqueue(0,'manual:'+ident,('manual',jid,ident,w.files,w.offset,w.evidence_end-w.left,99),
                       before_ready=lambda:_store(e,jid,mark,w))
    except (LookupError,ValueError,TypeError,KeyError):return False

def _sample_groups(e,jid,w,checked,event):
    from .story_end_review import _spoken_evidence
    from .heavy_work import heavy_work_slot
    total=w.evidence_end-w.left
    a=max(w.anchor-w.left+9.,checked-w.left-4 if checked else 0.)
    # Three bounded 17s probe windows. A missing probe is never a resolution.
    lo=max(8.,a+2.); hi=total-9.
    if lo>hi:return []
    if checked:
        centers=tuple(sorted(set(round(max(lo,min(hi,hi-x)),3) for x in (28.,14.,0.))))
    else:
        centers=(lo,(lo+hi)/2,hi)
    with heavy_work_slot(e.DATA/'heavy-work.lock',blocking=False,min_available_kb=700*1024):
        return _spoken_evidence(e.DATA/'sessions'/jid,w.files,w.offset,total,e.DATA,event.is_set,
                                budget=42.,probe_centers=centers,per_window=True)

def review(e,jid,ident,event,progress):
    """Return immutable render parameters, or rearm without emitting a clip."""
    rec=e.qry('SELECT * FROM manual_story_work WHERE mark_id=?',(ident,),True)
    if not rec or not rec['plan_json']:return None
    w=_load(rec)
    try:
        if any(p.is_symlink() or not p.is_file() for p in w.files):raise ValueError('Gravação original indisponível para a marcação')
        if rec['end_state']:
            verdict=m.Decision(rec['end_state'],rec['end_at'])
        else:
            progress(3,'Procurando desfecho da marcação')
            # Do not initiate additional outbound analysis; use an exact approved
            # result only if already present, otherwise the shared offline ASR.
            from .dynamic_layout import read_source_context
            home=Path(os.environ.get('CORTALIVE_PUBLISHER_HOME',Path.home()/'.cortalive-publisher-local'))
            state,a=read_source_context(home,ident,w.files,w.offset,w.evidence_end-w.left,full=True)
            verdict=m.decide_context(w,a) if state=='READY' else None
            if verdict is None:
                groups=_sample_groups(e,jid,w,rec['checked'],event)
                results=[m.decide(w,g) for g in groups]
                verified=[d for d in results if d.state=='confirmed']
                verdict=min(verified,key=lambda d:d.right) if verified else m.decide(w,[])
        if event.is_set():return None
        with e.LOCK,closing(e.db()) as c,c:
            job=c.execute('SELECT status FROM marks WHERE id=? AND job_id=?',(ident,jid)).fetchone()
            if not job or job['status']!='rendering':return None
            if verdict.state=='wait':
                c.execute('UPDATE manual_story_work SET checked=? WHERE mark_id=?',(w.evidence_end,ident))
                c.execute("UPDATE marks SET status='pending',note=? WHERE id=?",(WAIT,ident))
                return None
            c.execute('UPDATE manual_story_work SET end_state=?,end_at=? WHERE mark_id=?',(verdict.state,verdict.right,ident))
        dur=round(verdict.right-w.left,3)
        assert 5<=dur<=m.MAX_STORY_SECONDS
        return w.files,w.offset,dur,rec['part'],verdict.state
    except (ValueError,KeyError,TypeError,StopIteration,IndexError) as ex:
        e.exe("UPDATE marks SET status='error',note=? WHERE id=? AND status='rendering'",
              (str(ex)[:160],ident))
        return None

def finish(e,jid,ident,clip,duration):
    """Commit the continuation pin atomically with marking the current part done."""
    with e.LOCK,closing(e.db()) as c,c:
        rec=c.execute("SELECT * FROM manual_story_work WHERE mark_id=?",(ident,)).fetchone()
        if not rec:return False
        saved=c.execute('SELECT filename FROM clips WHERE id=? AND job_id=?',(clip,jid)).fetchone()
        if not saved or saved['filename']!=clip+'.mp4':return False
        stored=e.DATA/'clips'/saved['filename']
        try:
            st=stored.lstat()
            if not stat.S_ISREG(st.st_mode) or st.st_size<1024:return False
        except OSError:return False
        end=rec['end_state']; part=rec['part']
        status=c.execute('SELECT status FROM marks WHERE id=?',(ident,)).fetchone()
        if not status or status['status']!='rendering':return False
        note={'confirmed':'Desfecho confirmado','continues':'Continuação reservada',
              'interrupted':'Captura interrompida, desfecho não confirmado',
              'source_ended':'Fim da gravação, desfecho não confirmado',
              'safety_bound':'Limite de segurança da sequência, desfecho não confirmado'}.get(end)
        if not note:return False
        if end=='continues' and part<m.MAX_PARTS:
            child=hashlib.sha256(f"{rec['root_id']}:manual-story:{part+1}".encode()).hexdigest()[:32]
            c.execute("""INSERT OR IGNORE INTO marks(id,job_id,offset,created,status,clip_id,note)
                         VALUES(?,?,?,?,'pending','',?)""",(child,jid,rec['end_at'],time.time(),WAIT))
            c.execute("""INSERT OR IGNORE INTO manual_story_work(mark_id,root_id,parent_id,part,connection,start)
                         VALUES(?,?,?,?,?,?)""",(child,rec['root_id'],ident,part+1,rec['connection'],rec['end_at']))
        c.execute("UPDATE marks SET status='done',clip_id=?,note=? WHERE id=?",
                  (clip,f'{note} ({round(duration)}s)',ident))
    return True

