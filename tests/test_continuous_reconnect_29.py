"""Deterministic tests for continuous reconnection (issue #29)."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from core import capture_v26 as capture


class FakeClock:
    def __init__(self):
        self.now=0.0
    def monotonic(self):
        return self.now
    def sleep(self,seconds):
        self.now+=seconds


class FakeEngine:
    def __init__(self,folder,stop_after=None,pause_after=None):
        self.DATA=Path(folder)
        self.attempts=0
        self.stop_after=stop_after
        self.pause_after=pause_after
        self.state="CAPTURING"
        self.states=[]
        self.job_ids=[]
    def qry(self,sql,params=(),one=False):
        if sql.startswith('SELECT stop,state,pause_requested FROM jobs'):
            requested=self.pause_after is not None and self.attempts>=self.pause_after
            return {'stop':int(self.stop_after is not None and self.attempts>=self.stop_after),
                    'state':self.state,'pause_requested':int(requested)}
        if sql.startswith('SELECT state,pause_requested FROM jobs'):
            requested=self.pause_after is not None and self.attempts>=self.pause_after
            return {'state':self.state,'pause_requested':int(requested)}
        if sql.startswith('SELECT stop,state FROM jobs'):
            return {'stop':int(self.stop_after is not None and self.attempts>=self.stop_after),'state':self.state}
        if sql.startswith('SELECT stop FROM jobs'):
            return {'stop':int(self.stop_after is not None and self.attempts>=self.stop_after)}
        if sql.startswith('SELECT state FROM jobs'):
            return {'state':self.state}
        if sql.startswith('SELECT * FROM jobs'):
            return {'url':'https://kick.com/test-channel','platform':'kick'}
        if sql.startswith('SELECT cs.stream_id'):
            return None
        if sql.startswith('SELECT id FROM clips'):
            return []
        raise AssertionError(sql)
    def exe(self,sql,params=()):
        return 1
    def logjob(self,jid,state,message,segments=None,seconds=None):
        self.states.append(state);self.job_ids.append(jid)
        if state=='PAUSED':self.state='PAUSED'
        elif state=='RECONNECTING' and self.pause_after is not None and self.attempts>=self.pause_after:self.state='PAUSED'
    def find_source(self,url):
        self.attempts+=1
        raise ConnectionError('simulated network failure')


class ContinuousRetryTests(unittest.TestCase):
    def run_case(self,engine,probe):
        clock=FakeClock()
        with patch.object(capture.time,'monotonic',clock.monotonic), \
             patch.object(capture.time,'sleep',clock.sleep), \
             patch.object(capture.random,'uniform',return_value=1.0), \
             patch.object(capture,'probe_broadcast',side_effect=probe):
            capture.run_capture('test-job',engine)
        return clock

    def test_outage_longer_than_day_then_manual_stop(self):
        with tempfile.TemporaryDirectory() as d:
            e=FakeEngine(d,stop_after=1500)
            clock=self.run_case(e,lambda *args:None)
            self.assertGreater(clock.now,24*3600)
            self.assertEqual(e.attempts,1500)
            self.assertEqual(e.states[-1],'STOPPED')
            self.assertNotIn('DONE',e.states)
            self.assertNotIn('FAILED',e.states)

    def test_end_requires_repeated_explicit_evidence(self):
        with tempfile.TemporaryDirectory() as d:
            e=FakeEngine(d)
            self.run_case(e,lambda *args:('offline',))
            self.assertEqual(e.attempts,1)
            self.assertEqual(e.states[-1],'DONE')

    def test_unknown_resets_end_confirmation(self):
        c=capture.EndConfirmation()
        self.assertFalse(c.observe(('offline',),0))
        self.assertFalse(c.observe(None,40))
        self.assertFalse(c.observe(('offline',),80))
        self.assertFalse(c.observe(('offline',),109))
        self.assertTrue(c.observe(('offline',),110))

    def test_different_stream_requires_consistent_id(self):
        c=capture.EndConfirmation()
        self.assertFalse(c.observe(('new_stream','a'),0))
        self.assertFalse(c.observe(('new_stream','b'),60))
        self.assertTrue(c.observe(('new_stream','b'),90))

    def test_probe_does_not_treat_network_failure_as_offline(self):
        with tempfile.TemporaryDirectory() as d:
            e=FakeEngine(d)
            job={'url':'https://kick.com/test-channel','platform':'kick'}
            with patch.object(capture.subprocess,'run',side_effect=TimeoutError):
                self.assertIsNone(capture.probe_broadcast(job,e,'test-job'))
            with patch.object(capture.subprocess,'run',return_value=SimpleNamespace(returncode=1,stdout='')):
                self.assertIsNone(capture.probe_broadcast(job,e,'test-job'))
            with patch.object(capture.subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout=json.dumps({'online':False}))):
                self.assertEqual(capture.probe_broadcast(job,e,'test-job'),('offline',))

    def test_manual_pause_preserves_same_job_timeline_for_resume_after_boot(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)/'sessions'/'test-job';folder.mkdir(parents=True)
            original=[{'path':str(folder/'connection_4'/'seg_000010.ts'),'dur':20.0,'score':90,'connection':'connection_4'}]
            capture.save_timeline(folder,original)
            e=FakeEngine(d,pause_after=1)
            self.run_case(e,lambda *args:None)
            self.assertEqual(e.states[-1],'PAUSED')
            self.assertTrue(e.job_ids)
            self.assertEqual(set(e.job_ids),{'test-job'})
            self.assertEqual(capture.restore_timeline(folder,e,{'seconds':20,'segments':1}),original)

    def test_restored_timeline_preserves_pruned_offsets_and_numeric_order(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)
            e=SimpleNamespace(check_media=lambda p:20.0)
            paths=[]
            for n in (100,99):
                p=folder/f'connection_{n}'/'seg_000000.ts'
                p.parent.mkdir()
                p.write_bytes(b'test')
                paths.append(p)
            records=capture.restore_timeline(folder,e,{'seconds':100,'segments':5})
            self.assertEqual(records[0]['connection'],'unavailable')
            self.assertEqual(records[0]['dur'],60)
            self.assertEqual(capture.segment_count(records),5)
            self.assertEqual([Path(x['path']).parent.name for x in records[1:]],['connection_99','connection_100'])
            capture.save_timeline(folder,records)
            paths[1].unlink()
            self.assertEqual(capture.restore_timeline(folder,e,{}),records)

    def test_recover_uncommitted_tail_without_duplicating_history(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)
            e=SimpleNamespace(check_media=lambda p:20.0)
            first=folder/'connection_01'/'seg_000000.ts'
            first.parent.mkdir()
            first.write_bytes(b'test')
            records=capture.restore_timeline(folder,e,{})
            capture.save_timeline(folder,records)
            second=first.parent/'seg_000001.ts'
            second.write_bytes(b'test')
            result=capture.restore_timeline(folder,e,{},reconcile=True)
            self.assertEqual(len(result),2)
            self.assertEqual(sum(x['dur'] for x in result),40)
            self.assertEqual(result[0],records[0])
            self.assertEqual(result[1]['path'],str(second))

    def test_missing_video_between_connections_is_not_silently_joined(self):
        from core.context_v27 import clip_slice,crosses_connection
        with tempfile.TemporaryDirectory() as d:
            records=[]
            for i in range(10):
                p=Path(d)/f'{i}.ts'
                p.write_bytes(b'test')
                records.append({'path':str(p),'dur':20,'score':90,'connection':'a' if i<5 else 'b'})
            self.assertTrue(crosses_connection(records,100,200,45))
            self.assertIsNone(clip_slice(records,100,200,45))
            self.assertIsNotNone(clip_slice(records,50,200,45))
            self.assertIsNotNone(clip_slice(records,150,200,45))

    def test_no_growth_when_old_segment_disappears(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'seg.ts'
            p.write_bytes(b'test')
            changed,previous=capture.changed_files([p],())
            self.assertTrue(changed)
            p.unlink()
            changed,_=capture.changed_files([p],previous)
            self.assertFalse(changed)

    def test_does_not_overwrite_saved_connection_directory(self):
        with tempfile.TemporaryDirectory() as d:
            e=FakeEngine(d,stop_after=1)
            old=e.DATA/'sessions'/'test-job'/'connection_01'
            old.mkdir(parents=True)
            (old/'saved.ts').write_bytes(b'old')
            self.run_case(e,lambda *args:None)
            self.assertEqual((old/'saved.ts').read_bytes(),b'old')
            self.assertFalse((old.parent/'connection_02').exists())


if __name__=='__main__':
    unittest.main()
