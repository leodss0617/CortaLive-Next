import sqlite3
from pathlib import Path
from core.clip_library import add_filter_metadata
from scripts.termux_update_guard import api_status_is_idle

def test_only_confirmed_publications_and_playable_alternatives(tmp_path):
    ids=['a'*32,'b'*32,'c'*32]
    pub=tmp_path/'publisher.sqlite3'
    with sqlite3.connect(pub) as db:
        db.execute('create table clips(id,state)')
        db.executemany('insert into clips values(?,?)',zip(ids,['PUBLISHED','SUBMITTED','DRAFT']))
    rewrites=tmp_path/'edits';rewrites.mkdir()
    (rewrites/('d'*32+'.mp4')).write_bytes(b'fixture')
    (rewrites/('e'*32+'.mp4')).symlink_to(rewrites/('d'*32+'.mp4'))
    def qry(sql,params):
        assert set(params)==set(ids) and "state='done'" in sql
        return [{'parent_id':ids[0],'id':'d'*32},{'parent_id':ids[1],'id':'e'*32},{'parent_id':ids[2],'id':'f'*32}]
    records=[{'id':x,'title':x} for x in ids]
    assert add_filter_metadata(records,qry,tmp_path,pub)
    assert records[0]['published'] and records[0]['reedited']
    assert [c['published'] for c in records]==[True,False,False]
    assert [c['reedited'] for c in records]==[True,False,False]
    assert all(c['publication_known'] for c in records)

def test_metadata_in_clip_does_not_change_update_gate(tmp_path):
    clips=[{'id':'a'*32}]
    assert not add_filter_metadata(clips,lambda *_:[],tmp_path)
    assert clips==[{'id':'a'*32,'reedited':False,'published':False,'publication_known':False}]
    payload={'jobs':[],'clips':clips,'marks':[],'channels':[],'engine_online':True,
        'channel_detection':{},'total_clips':1,'max_streams':3,'active_captures':0,
        'render':{'current':{'kind':None,'task_id':None,'job_id':None,'progress':0,'note':'','cancelable':False,'cancel_requested':False},
            'queued':0,'manual_queued':0,'tasks':[]}}
    assert api_status_is_idle(payload)
    payload['active_captures']=1
    assert not api_status_is_idle(payload)
