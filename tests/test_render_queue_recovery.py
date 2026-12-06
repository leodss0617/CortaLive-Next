import threading
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from core import render_queue_v28 as queue


class RenderQueueRecoveryTests(unittest.TestCase):
    def test_automatic_candidate_survives_queue_recreation(self):
        with tempfile.TemporaryDirectory() as temp:
            data=Path(temp)
            session=data/'sessions'/'job-a'/'connection_01'
            session.mkdir(parents=True)
            source=session/'seg_000001.ts'
            source.write_bytes(b'saved capture block')
            engine=SimpleNamespace(DATA=data)
            task=('auto','job-a','4',(str(source),),12.0,90.0,91.0)
            with queue._condition:
                old_heap=list(queue._heap);old_keys=set(queue._keys)
                queue._heap.clear();queue._keys.clear()
            try:
                queue._persist_auto_candidate(engine,task,'worker interruption')
                self.assertEqual(queue.recover_auto_backlog(engine,'job-a'),1)
                self.assertEqual(queue.snapshot()['queued'],1)
                self.assertTrue((data/'sessions'/'job-a'/'render-backlog.json').is_file())
            finally:
                with queue._condition:
                    queue._heap[:]=old_heap;queue._keys.clear();queue._keys.update(old_keys)

    def test_recovery_rebuilds_an_old_automatic_candidate_from_the_timeline(self):
        with tempfile.TemporaryDirectory() as temp:
            data=Path(temp);job='job-legacy';folder=data/'sessions'/job
            folder.mkdir(parents=True);source=folder/'block.ts';source.write_bytes(b'captured block')
            class Engine:
                DATA=data
                MIN_AUTO_SCORE=86
                def qry(self,sql,params=(),one=False):
                    if 'SELECT * FROM jobs' in sql:return {'id':job}
                    return []
                def exe(self,*args):return 0
            engine=Engine();old_engine=queue._engine
            with queue._condition:
                old_heap=list(queue._heap);old_keys=set(queue._keys)
                queue._heap.clear();queue._keys.clear()
            try:
                queue._engine=engine
                with patch('core.capture_v26.restore_timeline',return_value=[
                    {'path':str(source),'dur':100,'score':95,'connection':'connection_01'}
                ]), patch('core.context_v27.appears_unfinished',return_value=False):
                    result=queue.recover(job,include_auto=True)
                self.assertEqual(result['auto_recovered'],1)
                self.assertEqual(queue.snapshot()['tasks'][0]['kind'],'auto')
                self.assertTrue((folder/'render-backlog.json').is_file())
            finally:
                with queue._condition:
                    queue._heap[:]=old_heap;queue._keys.clear();queue._keys.update(old_keys)
                    queue._engine=old_engine


    def test_short_final_recording_does_not_block_recovery_of_automatic_cuts(self):
        with tempfile.TemporaryDirectory() as temp:
            data=Path(temp);source=data/'sessions'/'job-short'/'connection_01'/'seg_000001.ts'
            source.parent.mkdir(parents=True);source.touch()
            mark={'id':'mark-short','offset':12}
            engine=SimpleNamespace(DATA=data,qry=lambda sql,*args: (
                {'state':'DONE'} if sql.startswith('SELECT state') else
                [mark] if sql.startswith('SELECT id,offset') else []))
            with patch.object(queue,'_engine',engine), patch.object(queue,'_mark_transition') as change:
                queue.schedule('job-short',[{'path':str(source),'dur':32,'score':94}],final=True)
            change.assert_called_once_with(engine,'mark-short','error',
                                           'Gravação encerrada sem 45s contínuos para esta marcação',('pending',))

    def test_auto_capture_candidate_is_enqueued_for_hybrid_before_render(self):
        with tempfile.TemporaryDirectory() as temp:
            data=Path(temp);source=data/'sessions'/'job-source'/'connection_01'/'seg_000001.ts'
            source.parent.mkdir(parents=True);source.write_bytes(b'stable source segment')
            class Engine:
                DATA=data
                MIN_AUTO_SCORE=86
                def qry(self,*args,**kwargs):return []
                def exe(self,*args,**kwargs):return 1
            observed=[]
            def observe(*args):
                observed.append(args)
                self.assertEqual(queue.snapshot()['tasks'],[], 'render became visible before source registration')
            old_heap,old_keys=list(queue._heap),set(queue._keys)
            with queue._condition:queue._heap.clear();queue._keys.clear()
            try:
                with patch.object(queue,'_enqueue_hybrid_source',side_effect=observe), \
                     patch.object(queue,'_persist_auto_candidate'), \
                     patch('core.context_v27.plan_story',return_value=((source,),10,90,10,100,False)):
                    queue._engine=Engine()
                    queue.schedule('job-source',[{'path':str(source),'dur':100,'score':95}],set(),-999)
                self.assertEqual(len(observed),1)
                self.assertEqual(observed[0][1],__import__('hashlib').sha256(b'job-source:0').hexdigest()[:32])
                self.assertEqual(observed[0][3],(source,))
                self.assertEqual(queue.snapshot()['tasks'][0]['kind'],'auto')
            finally:
                with queue._condition:
                    queue._heap[:]=old_heap;queue._keys.clear();queue._keys.update(old_keys)
                    queue._engine=None

    def test_resource_wait_uses_the_live_engine_instance_and_a_deadline(self):
        class Mode:
            def __init__(self):
                self.timeout = None

            def wait_until_ready(self, cancel_event, timeout, on_deferred):
                self.timeout = timeout
                return True

        live_mode = Mode()
        engine = SimpleNamespace(RESOURCE_MODE=live_mode)

        self.assertTrue(queue._wait_for_resources(engine, threading.Event()))
        self.assertEqual(live_mode.timeout, queue.RESOURCE_WAIT_SECONDS)
        self.assertLess(live_mode.timeout, 60)


if __name__ == '__main__':
    unittest.main()
