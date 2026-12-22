from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import threading
import time
from types import SimpleNamespace
from unittest import TestCase,mock
from core import block_retention as r, render_queue_v28 as queue


class BlockRetention(TestCase):
    def setUp(self):
        self.tmp=self.enterContext(TemporaryDirectory())
        self.root=Path(self.tmp)
        self.pub=self.root/'publisher';self.pub.mkdir()
        self.enterContext(mock.patch.dict(os.environ,{'CORTALIVE_PUBLISHER_HOME':str(self.pub)}))
        self.db=self.root/'main.sqlite'
        self.engine=SimpleNamespace(DATA=self.root,DB=self.db,LOCK=threading.RLock())
        self.jid='a'*32;self.folder=self.root/'sessions'/self.jid
        self.conn=self.folder/'connection_01';self.conn.mkdir(parents=True)
        self.now=time.time()
        with closing(sqlite3.connect(self.db)) as c, c:
            c.executescript("""
            CREATE TABLE jobs (id TEXT,state TEXT,platform TEXT,updated REAL);
            CREATE TABLE marks (job_id TEXT,status TEXT);
            CREATE TABLE clips (id TEXT,job_id TEXT,filename TEXT,created REAL);
            CREATE TABLE clip_originals (clip_id TEXT,manifest TEXT);
            CREATE TABLE clip_edits (id TEXT,job_id TEXT,parent_id TEXT,mode TEXT,state TEXT,updated REAL);
            """)
            c.execute("INSERT INTO jobs VALUES (?, 'CAPTURING', 'kick', ?)",(self.jid,self.now))
        with closing(sqlite3.connect(self.pub/'queue.sqlite3')) as c, c:
            c.execute("CREATE TABLE hybrid_events(source_manifest_json TEXT,state TEXT)")
        self.parts=[]
        for i in range(11):
            p=self.conn/f'seg_{i:06d}.ts';p.write_bytes(b'TS'*60)
            os.utime(p,(self.now-1000,self.now-1000))
            self.parts.append(p)
        self.rows=[dict(path=str(p),dur=200.,connection='connection_01') for p in self.parts]
        self.summary={'recorded_seconds':2200,
                      'current':dict(number=4,start_seconds=2000,elapsed_seconds=200,phase='recording',carry_in=False),
                      'recent_closed':[dict(number=(i+1),start_seconds=a,end_seconds=b,carry_story=False)
                                       for i,(a,b) in enumerate(((0,1600),(1600,1800),(1800,2000)))]}
        self.enterContext(mock.patch.object(queue,'snapshot',return_value={'current':{},'tasks':[],'remote':{}}))

    def prune(self):
        return r.prune_closed_blocks(self.engine,self.jid,self.folder,self.rows,self.summary,now=self.now)

    def clip(self,i,complete=False,age=80000,missing=False):
        key='b'*32
        movie=self.root/'clips';movie.mkdir(exist_ok=True)
        ready=self.root/'edits';ready.mkdir(exist_ok=True)
        content=b'\x00\x00\x00\x18ftyp'+b'x'*1300
        (movie/(key+'.mp4')).write_bytes(content)
        manifest=json.dumps({'job_id':self.jid,'files':[{'path':str(self.parts[i])}]})
        with closing(sqlite3.connect(self.db)) as c, c:
            c.execute('INSERT INTO clips VALUES (?,?,?,?)',(key,self.jid,key+'.mp4',self.now-age))
            c.execute('INSERT INTO clip_originals VALUES (?,?)',(key,manifest))
            if complete:
                for n,mode in enumerate(sorted(r.AUTO_MODES)):
                    ident=str(n)*32
                    c.execute("INSERT INTO clip_edits VALUES (?,?,?,?, 'done',?)",(ident,self.jid,key,mode,self.now-age))
                    if not missing or n: (ready/(ident+'.mp4')).write_bytes(content)
        return key,manifest

    def test_retire_only_closed_not_last_ten_minutes(self):
        self.assertEqual(self.prune(),(8,8*120))
        self.assertTrue(all(p.exists() for p in self.parts[8:]))
        self.assertEqual(len(self.rows),11)

    def test_protect_incomplete_variants_with_tail_but_release_other_raw(self):
        self.clip(2,complete=True,missing=True)
        self.assertEqual(self.prune(),(3,360))
        self.assertTrue(all(p.exists() for p in self.parts[2:7]))

    def test_complete_and_past_grace_never_remove_database_manifest_or_movies(self):
        cid,m=self.clip(2,complete=True)
        self.assertEqual(self.prune(),(8,960))
        with closing(sqlite3.connect(self.db)) as c, c:
            self.assertEqual(c.execute('SELECT manifest FROM clip_originals WHERE clip_id=?',(cid,)).fetchone()[0],m)
        self.assertEqual(len(list((self.root/'edits').glob('*.mp4'))),3)
        self.assertTrue((self.root/'clips'/(cid+'.mp4')).exists())

    def test_completed_variants_during_grace_still_protect_reedit(self):
        self.clip(2,complete=True,age=100)
        self.assertEqual(self.prune(),(3,360))
        self.assertTrue(self.parts[6].exists())

    def test_exact_pending_backlog_and_hybrid_source_still_pin(self):
        (self.folder/'render-backlog.json').write_text(json.dumps({'version':1,'tasks':[{'files':[str(self.parts[1])]}]}))
        with closing(sqlite3.connect(self.pub/'queue.sqlite3')) as c, c:
            c.execute("INSERT INTO hybrid_events VALUES (?, 'IN_FLIGHT')",(json.dumps({'files':[{'path':str(self.parts[3])}]}),))
        self.assertEqual(self.prune(),(6,720))
        self.assertTrue(self.parts[1].exists() and self.parts[3].exists())

    def test_existing_work_and_corrupt_protection_fail_closed(self):
        with mock.patch.object(queue,'snapshot',return_value={'current':{'job_id':self.jid},'tasks':[],'remote':{}}):
            self.assertEqual(self.prune(),(0,0))
        (self.folder/'render-backlog.json').write_text('not json')
        self.assertEqual(self.prune(),(0,0))
        (self.folder/'render-backlog.json').unlink()
        with closing(sqlite3.connect(self.db)) as c, c:c.execute("INSERT INTO marks VALUES (?, 'pending')",(self.jid,))
        self.assertEqual(self.prune(),(0,0))
        self.assertTrue(all(p.exists() for p in self.parts))

    def test_ignore_symlinks_and_still_open_new_files(self):
        elsewhere=self.root/'outside';elsewhere.write_text('test fixture')
        self.parts[1].unlink()
        self.parts[1].symlink_to(elsewhere)
        os.utime(self.parts[3],(self.now,self.now))
        self.assertEqual(self.prune(),(6,720))
        self.assertTrue(self.parts[1].is_symlink() and self.parts[3].exists())
        self.assertEqual(elsewhere.read_text(),'test fixture')

    def test_confirmed_finished_ledger_sweeper(self):
        self.summary['recent_closed'].append(dict(number=4,start_seconds=2000,end_seconds=2200,carry_story=False))
        self.summary['current']['phase']='finished'
        with closing(sqlite3.connect(self.db)) as c, c:c.execute("UPDATE jobs SET state='DONE'")
        (self.folder/'live-blocks.json').write_text(json.dumps(self.summary))
        (self.folder/'capture-timeline.json').write_text(json.dumps(self.rows))
        with mock.patch.object(r,'_sweep_at',0):
            self.assertEqual(r.prune_finished_sessions(self.engine),(8,960))
            self.assertEqual(r.prune_finished_sessions(self.engine),(0,0))
        self.assertEqual(len(json.loads((self.folder/'capture-timeline.json').read_text())),11)

    def test_open_story_and_unconfirmed_transfer_state_leave_raw_intact(self):
        self.summary['recent_closed'][0]['carry_story']=True
        self.assertEqual(self.prune(),(0,0))
        self.summary['recent_closed'][0]['carry_story']=False
        (self.pub/'queue.sqlite3').unlink()
        self.assertEqual(self.prune(),(0,0))
        self.assertTrue(all(p.exists() for p in self.parts))

    def four_blocks(self):
        self.summary['recent_closed']=[dict(number=i+1,start_seconds=i*400,end_seconds=(i+1)*400,carry_story=False) for i in range(5)]
        self.summary['current']=dict(number=6,start_seconds=2000,elapsed_seconds=200,phase='recording',carry_in=False)

    def test_rolling_last_three(self):
        self.four_blocks()
        self.assertEqual(self.prune(),(6,720))
        self.assertTrue(all(x.exists() for x in self.parts[6:]))

    def test_ready_older_raw_is_not_blocked_by_pending_variant(self):
        self.four_blocks(); cid,_=self.clip(1)
        with closing(sqlite3.connect(self.db)) as c,c:
            c.execute("INSERT INTO clip_edits VALUES (?,?,?,?, 'pending',?)",('d'*32,self.jid,cid,'auto_abertura',self.now))
        self.assertEqual(self.prune(),(1,120))
        self.assertTrue(all(p.exists() for p in self.parts[1:]))

    def test_outgoing_only_pins_listed_source(self):
        self.four_blocks()
        folder=self.root/'remote-outgoing'/('b'*32);folder.mkdir(parents=True)
        (folder/'concat.txt').write_text(f"file '{self.parts[0]}'\n")
        self.assertEqual(self.prune(),(5,600))
        self.assertTrue(self.parts[0].exists())

    def test_carry_story_across_keep_edge_keeps_predecessor(self):
        self.four_blocks();self.summary['recent_closed'][2]['carry_story']=True
        self.assertEqual(self.prune(),(4,480))
        self.assertTrue(all(p.exists() for p in self.parts[4:]))

    def test_pending_edit_without_manifest_blocks_cleanup(self):
        self.four_blocks()
        with closing(sqlite3.connect(self.db)) as c,c:
            c.execute("INSERT INTO clip_edits VALUES (?,?,?,?, 'pending',?)",('d'*32,self.jid,'e'*32,'auto_abertura',self.now))
        self.assertEqual(self.prune(),(0,0))

    def test_partial_paused_blocks_are_swept_without_removing_recent_blocks(self):
        self.four_blocks()
        with closing(sqlite3.connect(self.db)) as c,c:c.execute("UPDATE jobs SET state='PAUSED'")
        (self.folder/'live-blocks.json').write_text(json.dumps(self.summary))
        (self.folder/'capture-timeline.json').write_text(json.dumps(self.rows))
        with mock.patch.object(r,'_sweep_at',0):
            self.assertEqual(r.prune_finished_sessions(self.engine),(6,720))
        self.assertTrue(all(p.exists() for p in self.parts[6:]))

    def test_unknown_remote_transfer_list_fails_closed(self):
        self.four_blocks()
        (self.root/'remote-outgoing'/('b'*32)).mkdir(parents=True)
        self.assertEqual(self.prune(),(0,0))
