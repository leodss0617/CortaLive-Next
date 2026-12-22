"""Regression tests for capture-worker state after ENOSPC and pause races."""
from contextlib import closing
import errno
import json
import threading
import urllib.request
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest import mock

from core import engine


class MonitorWorkerFailureTests(unittest.TestCase):
    def setUp(self):
        self.root=self.enterContext(TemporaryDirectory())
        self.enterContext(mock.patch.object(engine,'DB',Path(self.root)/'next.sqlite3'))
        self.jid='a'*32

    def job(self,jid=None,state='QUEUED',pause=0):
        jid=jid or self.jid
        with closing(engine.db()) as conn, conn:
            conn.execute("""
                INSERT INTO jobs(id,url,platform,state,message,created,updated,segments,seconds,pause_requested)
                VALUES(?, 'https://kick.com/test','kick',?,'teste',1,1,12,240,?)
            """,(jid,state,pause))
        return jid

    def read(self,jid=None):
        return engine.qry('SELECT * FROM jobs WHERE id=?',(jid or self.jid,),True)

    def run_once(self,work,pending=None):
        with mock.patch.object(engine,'work',side_effect=work):
            # Observe one real loop iteration; avoid starting another recording.
            with mock.patch.object(engine.time,'sleep',side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):
                    engine.worker_loop(*(() if pending is None else (pending,)))
        return pending

    def test_full_disk_worker_exit_never_leaves_phantom_capture(self):
        self.job()
        def disk_full(jid):
            engine.logjob(jid,'CAPTURING')
            raise OSError(errno.ENOSPC,'synthetic full disk')
        self.run_once(disk_full)
        t=self.read()
        self.assertEqual(t['state'],'FAILED')
        self.assertIn('espaço',t['message'])
        self.assertEqual((t['segments'],t['seconds']),(12,240))

    def test_pause_requested_during_worker_failure_is_preserved(self):
        self.job()
        during=[]
        def fail(jid):
            engine.logjob(jid,'RECONNECTING')
            during.extend([engine.pause_manual_job(jid)['state'],self.read()['state']])
            raise OSError(errno.ENOSPC,'synthetic full disk')
        self.run_once(fail)
        self.assertEqual(during,['PAUSING','PAUSING'])
        t=self.read()
        self.assertEqual((t['id'],t['state'],t['pause_requested']), (self.jid,'PAUSED',1))

    def test_queued_manual_pause_never_starts_capture(self):
        self.job()
        self.assertEqual(engine.pause_manual_job(self.jid)['state'],'PAUSED')
        def no_work(_):
            self.fail('paused recording was started')
        self.run_once(no_work)
        self.assertEqual(self.read()['state'],'PAUSED')

    def test_retries_unsaved_terminal_state_after_sqlite_is_writable(self):
        self.job()
        exe=engine.exe
        def fail(jid):
            engine.logjob(jid,'CAPTURING')
            raise OSError(errno.ENOSPC,'synthetic full disk')
        def no_commit(sql,args=()):
            if args and any(isinstance(a,str) and a.startswith('Captura interrompida') for a in args):
                raise sqlite3.OperationalError('database or disk is full')
            return exe(sql,args)
        with mock.patch.object(engine,'exe',side_effect=no_commit):
            pending=self.run_once(fail,{})
        self.assertIn(self.jid,pending)
        self.assertEqual(self.read()['state'],'CAPTURING')
        self.run_once(lambda _: self.fail('abandoned recording restarted'),pending)
        self.assertEqual(self.read()['state'],'FAILED')
        self.assertEqual(pending,{})

    def test_successful_terminal_states_are_never_overwritten(self):
        self.job()
        self.run_once(lambda jid:engine.logjob(jid,'DONE','terminou'))
        self.assertEqual(self.read()['state'],'DONE')
        self.assertEqual(self.read()['message'],'terminou')

    def test_original_three_jobs_do_not_restart_after_engine_boot(self):
        for i,s in enumerate(('CAPTURING','CAPTURING','RECONNECTING')):
            self.job(str(i)*32,s,pause=1)
        engine.recover_jobs_after_boot()
        self.assertEqual([(x['state'],x['pause_requested']) for x in engine.qry('SELECT state,pause_requested FROM jobs ORDER BY id')],
                         [('PAUSED',1)]*3)
        self.run_once(lambda _:self.fail('boot must not restart paused jobs'))

    def api(self,action):
        from http.server import ThreadingHTTPServer
        with ThreadingHTTPServer(('127.0.0.1',0),engine.Handler) as server:
            worker=threading.Thread(target=server.handle_request,daemon=True)
            worker.start()
            req=urllib.request.Request(f'http://127.0.0.1:{server.server_port}/api/jobs/{self.jid}/{action}',
                                       method='POST',data=b'{}',
                                       headers={'Authorization':'Bearer '+engine.KEY,'Content-Type':'application/json'})
            with urllib.request.urlopen(req,timeout=5) as response:
                result=json.load(response)
            worker.join(timeout=5)
            self.assertFalse(worker.is_alive())
            return result

    def test_stop_queued_monitor_through_api_never_leaves_stale_queue(self):
        self.job()
        self.assertTrue(self.api('stop')['ok'])
        self.assertEqual(self.read()['state'],'STOPPED')
        self.run_once(lambda _:self.fail('stopped queued job was started'))

    def test_stop_during_pause_keeps_worker_active_until_exit(self):
        self.job()
        during=[]
        def stop_in_capture(jid):
            engine.logjob(jid,'CAPTURING')
            during.extend([self.api('pause')['state'],self.api('stop')['ok'],self.read()['state']])
        self.run_once(stop_in_capture)
        self.assertEqual(during,['PAUSING',True,'PAUSING'])
        self.assertEqual((self.read()['state'],self.read()['pause_requested']),('STOPPED',0))
