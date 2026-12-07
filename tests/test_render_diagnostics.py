import json
import sqlite3
from pathlib import Path
import pytest
from core import render_diagnostics as d, render_queue_v28 as q

JOB='1'*32
MARK='2'*32
EDIT='3'*32
ORIGINAL='4'*32
AUTO='5'*32

class Fake:
    def __init__(self,root):
        self.DATA=root
        self.db=sqlite3.connect(':memory:')
        self.db.row_factory=sqlite3.Row
        self.db.executescript("""
          CREATE TABLE jobs(id TEXT PRIMARY KEY,state TEXT);
          CREATE TABLE marks(id TEXT PRIMARY KEY,job_id TEXT,offset REAL,status TEXT,created REAL,note TEXT);
          CREATE TABLE clips(id TEXT PRIMARY KEY);
          CREATE TABLE clip_edits(id TEXT PRIMARY KEY,job_id TEXT,parent_id TEXT,mode TEXT,state TEXT,
              attempts INTEGER,updated REAL,error TEXT);
          INSERT INTO jobs VALUES('%s','DONE');
        """%JOB)
        self.window=None
    def qry(self,sql,params=(),one=False):
        r=self.db.execute(sql,params)
        if one:
            row=r.fetchone()
            return dict(row) if row else None
        return [dict(x) for x in r.fetchall()]
    def exe(self,sql,params=()):
        r=self.db.execute(sql,params)
        self.db.commit()
        return r.rowcount
    def original_window(self,ident):
        return self.window if ident==ORIGINAL else None
    def edition_window(self,ident,mode):
        return self.original_window(ident)
    def worker_only(self):return False

@pytest.fixture()
def engine(tmp_path,monkeypatch):
    e=Fake(tmp_path.resolve())
    for name,value in {'_engine':e,'_heap':[],'_keys':set(),'_last_result':{},
                       '_last_result_kind':None,'_verified_auto_retries':set(),'_remote_current':{},'_active_task_id':None,
                       '_current':{'kind':None}}.items():
        monkeypatch.setattr(q,name,value)
    return e

def source(engine):
    base=engine.DATA/'sessions'/JOB
    conn=base/'connection_01';conn.mkdir(parents=True)
    f=conn/'seg_000000.ts';f.write_bytes(b'test'*188)
    (base/'capture-timeline.json').write_text(json.dumps([{'path':str(f),'dur':90,'connection':'connection_01'}]))
    return f

def test_manually_failed_mark_retry_only_once(engine):
    f=source(engine)
    engine.exe("INSERT INTO marks VALUES(?,?,?,'error',1,?)",(MARK,JOB,45,'/private/error'))
    result=d.status(engine)
    assert result['engine_online'] and result['tasks'][0]['can_retry']
    assert '/private' not in json.dumps(result)
    assert d.retry(engine,'manual',MARK)=={'queued':True,'kind':'manual','id':MARK}
    assert engine.qry('SELECT status FROM marks',one=True)['status']=='pending'
    assert q._heap[0][2][3]==(f,)
    with pytest.raises(ValueError):d.retry(engine,'manual',MARK)
    assert len(q._heap)==1

def test_missing_or_unfinished_capture_is_not_retryable(engine):
    f=source(engine);f.unlink()
    engine.exe("INSERT INTO marks VALUES(?,?,?,'error',1,'')",(MARK,JOB,45))
    state=d.status(engine)['tasks'][0]
    assert state['state']=='missing_source' and not state['can_retry']
    with pytest.raises(ValueError):d.retry(engine,'manual',MARK)
    engine.exe("UPDATE jobs SET state='CAPTURING'")
    state=d.status(engine)['tasks'][0]
    assert state['state']=='waiting' and not state['can_retry']
    assert not q._heap

def test_edit_reuses_its_id_and_rechecks_parent(engine):
    f=source(engine);engine.window=({'offset':1,'duration':16},[f])
    engine.exe("INSERT INTO clips VALUES(?)",(ORIGINAL,))
    engine.exe("INSERT INTO clip_edits VALUES(?,?,?,'extend_10','error',2,1,'private')",(EDIT,JOB,ORIGINAL))
    state=d.status(engine)['tasks'][0]
    assert state['can_retry'] and state['kind']=='edit'
    assert d.retry(engine,'edit',EDIT)['id']==EDIT
    assert engine.qry('SELECT state,attempts FROM clip_edits',one=True)=={'state':'pending','attempts':0}
    assert q._heap[0][2][2]==EDIT
    assert engine.qry('SELECT id FROM clips')==[{'id':ORIGINAL}]
    with pytest.raises(ValueError):d.retry(engine,'edit',EDIT)

def test_automatic_retry_needs_same_files_not_old_unverified_backlog(engine):
    f=source(engine)
    task=('auto',JOB,AUTO,(f,),0,25,92)
    assert q._persist_auto_candidate(engine,task,'erro')
    q._record_result(engine,task,'failed','failure at /private/path')
    assert d.status(engine)['tasks'][0]['can_retry']
    f.write_bytes(b'changed')
    assert not d.status(engine)['tasks'][0]['can_retry']
    with pytest.raises(ValueError):d.retry(engine,'auto',AUTO)
    p=q._backlog_path(engine,JOB);p.unlink()
    assert q._persist_auto_candidate(engine,task,'erro')
    assert d.retry(engine,'auto',AUTO)['id']==AUTO
    assert q._task_key(task) in q._verified_auto_retries
    with pytest.raises(ValueError):d.retry(engine,'auto',AUTO)

def test_phases_keep_paths_out_and_do_not_change_snapshot_contract(engine,monkeypatch):
    monkeypatch.setattr(q,'_current',{'kind':'edit','job_id':JOB,'task_id':None,'progress':24,'note':'Transcrevendo áudio /private'})
    monkeypatch.setattr(q,'_active_task_id',EDIT)
    row=d.status(engine)['tasks'][0]
    assert (row['state'],row['id'],row['progress'])==('analysis',EDIT,24)
    assert '/private' not in row['message']
    assert q.snapshot()['current']['task_id'] is None
    q._current.update(note='Codificando vídeo',progress=72)
    assert d.status(engine)['tasks'][0]['state']=='rendering'
    q._current.update(note='Aguardando lock',progress=2)
    assert d.status(engine)['tasks'][0]['state']=='waiting'
    with pytest.raises(ValueError):d.retry(engine,'edit','../wrong')
