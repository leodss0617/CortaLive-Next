import threading
import unittest

from core import render_queue_v28 as queue


class FakeEngine:
    def __init__(self):
        self.marks = {'manual-1': 'pending'}

    def qry(self, sql, params=(), one=False):
        mark_id = params[0]
        result = {'status': self.marks.get(mark_id)} if mark_id in self.marks else None
        return result if one else ([result] if result else [])

    def exe(self, sql, params=()):
        mark_id = params[2] if 'status=?' in sql else params[-1]
        target = params[0] if 'status=?' in sql else None
        if target == 'cancelled' or 'status="cancelled"' in sql:
            if self.marks.get(mark_id) not in ('pending', 'rendering'):
                return 0
            self.marks[mark_id] = 'cancelled'
            return 1
        if target == 'pending':
            if self.marks.get(mark_id) not in ('pending', 'rendering'):
                return 0
            self.marks[mark_id] = 'pending'
            return 1
        if target == 'rendering' or 'status="rendering"' in sql:
            if self.marks.get(mark_id) != 'pending':
                return 0
            self.marks[mark_id] = 'rendering'
            return 1
        return 0


class RenderQueueCancellationTests(unittest.TestCase):
    def setUp(self):
        self.engine = FakeEngine()
        self.old_engine = queue._engine
        self.old_current = queue._current
        with queue._condition:
            self.old_heap = list(queue._heap)
            self.old_keys = set(queue._keys)
            self.old_retry_attempts = dict(queue._retry_attempts)
            self.old_retry_at = dict(queue._retry_at)
            queue._heap.clear()
            queue._keys.clear()
            queue._retry_attempts.clear(); queue._retry_at.clear()
            queue._current = {'kind': None, 'task_id': None, 'job_id': None,
                              'progress': 0, 'note': '', 'cancel_event': None}
            queue._engine = self.engine

    def tearDown(self):
        with queue._condition:
            queue._heap[:] = self.old_heap
            queue._keys.clear(); queue._keys.update(self.old_keys)
            queue._retry_attempts.clear(); queue._retry_attempts.update(self.old_retry_attempts)
            queue._retry_at.clear(); queue._retry_at.update(self.old_retry_at)
            queue._current = self.old_current
            queue._engine = self.old_engine

    def test_cancel_removes_only_the_matching_queued_manual_mark(self):
        queue._enqueue(0, 'manual:manual-1', ('manual', 'job-a', 'manual-1', (), 0, 90, 99))
        queue._enqueue(10, 'auto:job-b:7', ('auto', 'job-b', '7', (), 0, 90, 91))

        result = queue.cancel_manual('manual-1')

        self.assertTrue(result['cancelled'])
        self.assertEqual(self.engine.marks['manual-1'], 'cancelled')
        self.assertEqual(len(queue._heap), 1)
        self.assertEqual(queue._heap[0][2][0], 'auto')

    def test_cancel_signals_only_the_matching_active_manual_process(self):
        cancel_event = threading.Event()
        queue._current = {'kind': 'manual', 'task_id': 'manual-1', 'job_id': 'job-a',
                          'progress': 0, 'note': 'Preparando marcação',
                          'cancel_event': cancel_event}

        result = queue.cancel_manual('manual-1')

        self.assertTrue(result['cancelled'])
        self.assertTrue(cancel_event.is_set())
        self.assertEqual(self.engine.marks['manual-1'], 'cancelled')
        self.assertEqual(queue._current['task_id'], 'manual-1')

    def test_high_pressure_releases_only_idle_engine_model_cache(self):
        class Mode:
            def release_idle_caches(self, clear): clear()
        self.engine.MODEL_CACHE = {'base': object()}
        self.engine.TRANSCRIBE_LOCK = threading.RLock()
        self.engine.RESOURCE_MODE = Mode()

        released = queue._release_idle_cache(self.engine, {
            'enabled': True, 'safe_optimization': False, 'pressure': 'high'})

        self.assertTrue(released)
        self.assertEqual(self.engine.MODEL_CACHE, {})

    def test_high_pressure_does_not_clear_cache_while_render_task_is_active(self):
        class Mode:
            def release_idle_caches(self, clear): clear()
        self.engine.MODEL_CACHE = {'base': object()}
        self.engine.TRANSCRIBE_LOCK = threading.RLock()
        self.engine.RESOURCE_MODE = Mode()
        queue._current = {'kind': 'manual', 'task_id': 'manual-1', 'job_id': 'job-a',
                          'progress': 1, 'note': 'Renderizando', 'cancel_event': None}

        released = queue._release_idle_cache(self.engine, {
            'enabled': True, 'safe_optimization': False, 'pressure': 'high'})

        self.assertFalse(released)
        self.assertEqual(set(self.engine.MODEL_CACHE), {'base'})

    def test_adaptive_pressure_race_keeps_manual_mark_pending_and_requeues_it(self):
        task = ('manual', 'job-a', 'manual-1', ('segment.mp4',), 0, 90, 99)

        queue._defer_unavailable_task(task, self.engine)

        self.assertEqual(self.engine.marks['manual-1'], 'pending')
        self.assertEqual(len(queue._heap), 1)
        self.assertEqual(queue._heap[0][2], task)
        self.assertGreater(queue._retry_at[queue._task_key(task)], __import__('time').monotonic())

    def test_interrupted_automatic_render_is_requeued_behind_manual_mark(self):
        task = ('auto', 'job-b', '7', ('segment.mp4',), 0, 90, 91)
        key = 'auto:job-b:7'
        queue._enqueue(10, key, task)
        with queue._condition:
            queue._heap.clear()
            queue._current = {'kind': 'auto', 'task_id': None, 'job_id': 'job-b',
                              'progress': 12, 'note': 'Codificando',
                              'cancel_event': None}
            queue._heap.append((0, next(queue._serial),
                                ('manual', 'job-a', 'manual-1', (), 0, 90, 99)))
            queue._keys.add('manual:manual-1')
            queue._condition.notify_all()

        requeued = queue._requeue_interrupted_auto(task)

        self.assertTrue(requeued)
        self.assertEqual([entry[2][0] for entry in sorted(queue._heap)], ['manual', 'auto'])
        self.assertIn(key, queue._keys)

    def test_automatic_and_finished_tasks_are_not_cancelable(self):
        queue._enqueue(10, 'auto:job-b:7', ('auto', 'job-b', '7', (), 0, 90, 91))
        self.engine.marks['manual-1'] = 'done'

        self.assertFalse(queue.cancel_manual('7')['cancelled'])
        self.assertFalse(queue.cancel_manual('manual-1')['cancelled'])
        self.assertEqual(len(queue._heap), 1)


if __name__ == '__main__':
    unittest.main()
