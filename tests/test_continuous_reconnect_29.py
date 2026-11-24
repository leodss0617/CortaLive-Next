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
    def __init__(self,folder,stop_after=None):
        self.DATA=Path(folder)
        self.attempts=0
        self.stop_after=stop_after
        self.states=[]
    def qry(self,sql,params=(),one=False):
        if sql.startswith('SELECT stop FROM jobs'):
            return {'stop':int(self.stop_after is not None and self.attempts>=self.stop_after)}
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
        self.states.append(state)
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
