"""Storage contract: raw deletion needs evidence from a durable accepted primary.

The pre-Dec14 rolling-only tests expected deletion without accepted coverage.
That no longer describes the production safety contract. Use the real schema,
exact source identity, an MP4 container fixture, and isolated filesystem.
"""
from contextlib import closing
import json, os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import threading,time
from types import SimpleNamespace
from unittest import TestCase,mock
from core import block_retention as r, render_queue_v28 as queue, engine as e

class BlockRetention(TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory()))
        self.pub=self.root/'publisher';self.pub.mkdir()
        self.db=self.root/'main.sqlite'
        self.enterContext(mock.patch.dict(os.environ,{'CORTALIVE_PUBLISHER_HOME':str(self.pub)}))
        self.enterContext(mock.patch.object(e,'DATA',self.root))
        self.enterContext(mock.patch.object(e,'DB',self.db))
        self.enterContext(mock.patch.object(queue,'snapshot',return_value={'current':{},'tasks':[],'remote':{}}))
        self.engine=SimpleNamespace(DATA=self.root,DB=self.db,LOCK=threading.RLock())
        self.jid='a'*32;self.folder=self.root/'sessions'/self.jid
        self.conn=self.folder/'connection_01';self.conn.mkdir(parents=True)
        self.now=time.time()
        with closing(e.db()) as c,c:
            c.execute("INSERT INTO jobs(id,url,platform,state,message,created,updated) VALUES(?,?,'kick','CAPTURING','',?,?)",(self.jid,'https://kick.com/test',self.now-500,self.now))
        with closing(sqlite3.connect(self.pub/'queue.sqlite3')) as c,c:
            c.execute("CREATE TABLE hybrid_events(source_manifest_json TEXT,state TEXT)")
        self.parts=[]
        for i in range(11):
            p=self.conn/f'seg_{i:06d}.ts';p.write_bytes(b'TS'*60);os.utime(p,(self.now-1000,self.now-1000));self.parts.append(p)
        self.rows=[dict(path=str(p),dur=200.,connection='connection_01') for p in self.parts]
        self.summary={'recorded_seconds':2200,'current':dict(number=4,start_seconds=2000,elapsed_seconds=200,phase='recording',carry_in=False),
                      'recent_closed':[dict(number=i+1,start_seconds=a,end_seconds=b,carry_story=False)
                                       for i,(a,b) in enumerate(((0,1200),(1200,1600),(1600,2000)))]}
        self.marker=self.root/'vps-retire-after-save.enabled'
        self.marker.touch();(self.root/'vps-inbox-since').write_text(str(self.now-1000))
        self.n=0

    def sql(self,sql,params=()):
        with closing(sqlite3.connect(self.db)) as c,c:return c.execute(sql,params).fetchall()

    def clip(self,a,b,*,accepted=1,age=80000,offset=0.,seconds=None,hold=None,platform='kick',movie=True,single=False):
        self.n+=1
        cid=f'{self.n:032x}'; files=[]
        for p in self.parts[a:b]:
            st=p.stat();files.append({'path':str(p),'size':st.st_size,'mtime_ns':st.st_mtime_ns})
        seconds=seconds if seconds is not None else 200.*(b-a)-offset
        m={'job_id':self.jid,'files':files,'offset':offset,'duration':seconds}
        if hold is not None:m['framing_review_hold_until']=hold
        if single:m['single_story']=True
        self.sql("INSERT INTO clips(id,job_id,filename,title,score,duration,created,source_platform,capture_accepted) VALUES(?,?,?,?,?,?,?,?,?)",(cid,self.jid,cid+'.mp4','fixture',90,seconds,self.now-age,platform,accepted))
        self.sql('INSERT INTO clip_originals VALUES (?,?)',(cid,json.dumps(m)))
        if movie:
            out=self.root/'clips';out.mkdir(exist_ok=True)
            (out/(cid+'.mp4')).write_bytes(b'\x00\x00\x00\x18ftyp'+b'x'*1300)
        return cid,m

    def prune(self,**kw):
        return r.prune_closed_blocks(self.engine,self.jid,self.folder,self.rows,self.summary,now=self.now,**kw)

    def assert_present(self,*indices):
        for i in indices:self.assertTrue(self.parts[i].exists(),f'raw {i} unexpectedly missing')

    def test_no_accepted_saved_clip_no_deletion(self):
        self.assertEqual(self.prune(),(0,0));self.assert_present(*range(11))

    def test_accepted_coverage_retires_only_whole_verified_segments(self):
        cid,m=self.clip(0,3,offset=100,seconds=400)
        self.assertEqual(self.prune(),(1,120))
        self.assertFalse(self.parts[1].exists());self.assert_present(0,2,3,10)
        self.assertEqual(self.sql('SELECT manifest FROM clip_originals WHERE clip_id=?',(cid,))[0][0],json.dumps(m))
        self.assertTrue((self.root/'clips'/(cid+'.mp4')).is_file())

    def test_unsaved_unaccepted_and_hybrid_never_delete(self):
        self.clip(0,1,movie=False);self.clip(2,3,accepted=0);self.clip(4,5,platform='hybrid')
        self.assertEqual(self.prune(),(0,0));self.assert_present(*range(11))

    def test_changed_raw_and_symlink_never_delete(self):
        self.clip(0,1);self.clip(2,3)
        self.parts[0].write_bytes(b'changed')
        outside=self.root/'outside';outside.write_bytes(b'not raw')
        self.parts[2].unlink();self.parts[2].symlink_to(outside)
        self.assertEqual(self.prune(),(0,0));self.assertEqual(outside.read_bytes(),b'not raw')
        self.assertTrue(self.parts[2].is_symlink())

    def test_dry_run_does_not_write_receipt_or_delete(self):
        self.clip(0,3)
        self.assertEqual(self.prune(dry_run=True),(3,360))
        self.assert_present(*range(11));self.assertFalse((self.folder/'retired-raw-v1.json').exists())
        self.assertEqual(self.prune(),(3,360));self.assertTrue((self.folder/'retired-raw-v1.json').is_file())
        self.assertEqual(self.prune(),(0,0))

    def test_latest_two_completed_segments_protected(self):
        self.clip(8,11)
        self.assertEqual(self.prune(),(1,120));self.assert_present(9,10)

    def test_visual_review_hold_pins_even_with_other_accepted_coverage(self):
        self.clip(0,3)
        self.clip(1,2,hold=self.now+3600)
        self.assertEqual(self.prune(),(2,240));self.assert_present(1)

    def test_expired_visual_review_hold_does_not_pin_forever(self):
        self.clip(0,1,hold=self.now-1)
        self.assertEqual(self.prune(),(1,120))

    def test_pending_reedit_pins_exact_and_next_four(self):
        self.clip(0,3);self.clip(3,6)
        cid,_=self.clip(1,2)
        self.sql("INSERT INTO clip_edits(id,parent_id,job_id,mode,state,created,updated) VALUES(?,?,?,?,?,?,?)",('d'*32,cid,self.jid,'variacao_reacao','pending',self.now,self.now))
        self.assertEqual(self.prune(),(1,120));self.assert_present(*range(1,6))

    def test_pending_edit_without_manifest_blocks_cleanup(self):
        self.clip(0,3)
        self.sql("INSERT INTO clip_edits(id,parent_id,job_id,mode,state,created,updated) VALUES(?,?,?,?,?,?,?)",('d'*32,'e'*32,self.jid,'variacao_reacao','pending',self.now,self.now))
        self.assertEqual(self.prune(),(0,0));self.assert_present(*range(11))

    def test_exact_backlog_and_hybrid_source_pin(self):
        self.clip(0,3);self.clip(3,6)
        (self.folder/'render-backlog.json').write_text(json.dumps({'version':1,'tasks':[{'files':[str(self.parts[1])]}]}))
        with closing(sqlite3.connect(self.pub/'queue.sqlite3')) as c,c:
            c.execute("INSERT INTO hybrid_events VALUES (?, 'IN_FLIGHT')",(json.dumps({'files':[{'path':str(self.parts[3])}]}),))
        self.assertEqual(self.prune(),(4,480));self.assert_present(1,3,6)

    def test_corrupt_backlog_and_active_job_fail_closed(self):
        self.clip(0,3)
        with mock.patch.object(queue,'snapshot',return_value={'current':{'job_id':self.jid,'kind':'auto'},'tasks':[],'remote':{}}):
            self.assertEqual(self.prune(),(0,0))
        (self.folder/'render-backlog.json').write_text('not json')
        self.assertEqual(self.prune(),(0,0));self.assert_present(*range(11))

    def test_pending_manual_mark_blocks_cleanup(self):
        self.clip(0,3)
        self.sql("INSERT INTO marks(id,job_id,offset,created,status) VALUES(?,?,?,?,'pending')",('d'*32,self.jid,50,self.now))
        self.assertEqual(self.prune(),(0,0));self.assert_present(*range(11))

    def test_missing_transfer_ledger_fails_closed(self):
        self.clip(0,3);(self.pub/'queue.sqlite3').unlink()
        self.assertEqual(self.prune(),(0,0));self.assert_present(*range(11))

    def test_exact_outgoing_pin(self):
        self.clip(0,3)
        remote=self.root/'remote-outgoing'/('b'*32);remote.mkdir(parents=True)
        (remote/'concat.txt').write_text(f"file '{self.parts[0]}'\n")
        self.assertEqual(self.prune(),(2,240));self.assert_present(0)

    def test_unknown_outgoing_list_fails_closed(self):
        self.clip(0,3);(self.root/'remote-outgoing'/('b'*32)).mkdir(parents=True)
        self.assertEqual(self.prune(),(0,0));self.assert_present(*range(11))

    def test_confirmed_finished_sweep_retires_saved_coverage_only(self):
        self.clip(8,11)
        self.sql("UPDATE jobs SET state='DONE'")
        (self.folder/'live-blocks.json').write_text(json.dumps(self.summary))
        (self.folder/'capture-timeline.json').write_text(json.dumps(self.rows))
        with mock.patch.object(r,'_sweep_at',0):
            self.assertEqual(r.prune_finished_sessions(self.engine),(3,360))
            self.assertEqual(r.prune_finished_sessions(self.engine),(0,0))
        self.assert_present(*range(8))
        self.assertEqual(len(json.loads((self.folder/'capture-timeline.json').read_text())),11)

    def test_legacy_closed_block_requires_complete_coverage_and_grace(self):
        self.marker.unlink()
        # Pre-inbox jobs require coverage of the entire old closed block.
        (self.root/'vps-inbox-since').write_text(str(self.now+1))
        self.clip(0,3);self.assertEqual(self.prune(),(0,0))
        self.clip(3,6,age=100);self.assertEqual(self.prune(),(0,0))
        self.sql('UPDATE clips SET created=?',(self.now-80000,))
        self.assertEqual(self.prune(),(6,720));self.assert_present(*range(6,11))

    def test_legacy_carry_story_across_keep_edge_pins_predecessor(self):
        self.marker.unlink()
        (self.root/'vps-inbox-since').write_text(str(self.now+1))
        self.clip(0,3);self.clip(3,6)
        self.summary['recent_closed'][0]['carry_story']=True
        self.assertEqual(self.prune(),(0,0));self.assert_present(*range(11))

    def test_resume_anchor_protects_remaining_story(self):
        self.clip(0,3);self.clip(3,6)
        (self.folder/'story-resume.json').write_text(json.dumps({'end':601.,'score':90}))
        self.assertEqual(self.prune(),(3,360));self.assert_present(*range(3,11))

    def test_paused_session_sweep_keeps_uncovered_and_recent_raw(self):
        self.clip(0,3);self.clip(8,11)
        self.sql("UPDATE jobs SET state='PAUSED'")
        (self.folder/'live-blocks.json').write_text(json.dumps(self.summary))
        (self.folder/'capture-timeline.json').write_text(json.dumps(self.rows))
        with mock.patch.object(r,'_sweep_at',0):
            self.assertEqual(r.prune_finished_sessions(self.engine),(4,480))
        self.assert_present(3,4,5,6,7,9,10)

    def test_partial_prior_receipt_allows_remaining_verified_segments_only(self):
        self.clip(0,3)
        with mock.patch.object(r,'MAX_FILES',1):
            self.assertEqual(self.prune(),(1,120))
            self.assertEqual(self.prune(),(1,120))
        self.assertEqual(self.prune(),(1,120))
        self.assertEqual(self.prune(),(0,0));self.assert_present(*range(3,11))

    def test_single_story_requires_delivery_before_retirement(self):
        cid,_=self.clip(0,3,single=True)
        self.assertEqual(self.prune(),(0,0))
        self.sql('CREATE TABLE IF NOT EXISTS single_story_delivery (clip_id TEXT PRIMARY KEY)')
        self.sql('INSERT INTO single_story_delivery(clip_id) VALUES (?)',(cid,))
        self.assertEqual(self.prune(),(3,360))
