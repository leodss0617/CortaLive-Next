import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import heavy_work
from core.heavy_work import WorkUnavailable, heavy_work_slot


class HeavyWorkTests(unittest.TestCase):
    def test_adaptive_mode_uses_configured_cortalive_data_directory(self):
        with tempfile.TemporaryDirectory() as temp:
            with patch.dict(os.environ, {'CORTALIVE_DATA': temp}):
                heavy_work._RESOURCE_MODE = None
                try:
                    mode = heavy_work._resource_mode()
                    self.assertEqual(mode.state_path, Path(temp) / 'resource-mode.json')
                finally:
                    heavy_work._RESOURCE_MODE = None

    def test_low_physical_memory_defers_before_creating_lock(self):
        with tempfile.TemporaryDirectory() as temp:
            lock_path = Path(temp) / 'heavy-work.lock'
            with self.assertRaises(WorkUnavailable):
                with heavy_work_slot(lock_path, min_available_kb=2_500_000,
                                     memory_reader=lambda: 900_000):
                    self.fail('inference slot must remain closed on low RAM')
            self.assertFalse(lock_path.exists())

    def test_adaptive_mode_defers_publisher_work_without_lowering_physical_guard(self):
        class Mode:
            def admit_work(self): return False
        with tempfile.TemporaryDirectory() as temp:
            lock_path = Path(temp) / 'heavy-work.lock'
            with self.assertRaises(WorkUnavailable):
                with heavy_work_slot(lock_path, min_available_kb=2_500_000,
                                     memory_reader=lambda: 5_000_000, resource_mode=Mode()):
                    self.fail('adaptive pressure must defer publisher inference')
            self.assertFalse(lock_path.exists())

    def test_pressure_change_does_not_interrupt_work_after_admission(self):
        class Mode:
            def __init__(self): self.calls = 0
            def admit_work(self):
                self.calls += 1
                return self.calls <= 2
        with tempfile.TemporaryDirectory() as temp:
            mode = Mode()
            with heavy_work_slot(Path(temp) / 'heavy-work.lock', resource_mode=mode):
                self.assertEqual(mode.calls, 2)
            self.assertEqual(mode.calls, 2)

    def test_engine_and_publisher_share_lock_across_processes(self):
        with tempfile.TemporaryDirectory() as temp:
            lock_path = Path(temp) / 'heavy-work.lock'
            script = "import sys; from pathlib import Path; from core.heavy_work import WorkUnavailable, heavy_work_slot; p=Path(sys.argv[1]);\ntry:\n with heavy_work_slot(p): print('acquired')\nexcept WorkUnavailable: print('deferred')\n"
            with heavy_work_slot(lock_path, blocking=True):
                result = subprocess.run([sys.executable, '-c', script, str(lock_path)],
                                        capture_output=True, text=True, check=True)
                self.assertEqual(result.stdout.strip(), 'deferred')

    def test_blocking_engine_lock_has_a_bounded_wait(self):
        with tempfile.TemporaryDirectory() as temp:
            lock_path = Path(temp) / 'heavy-work.lock'
            with heavy_work_slot(lock_path, blocking=True):
                started = __import__('time').monotonic()
                with self.assertRaises(WorkUnavailable):
                    with heavy_work_slot(lock_path, blocking=True, lock_timeout=0.15):
                        self.fail('a busy renderer lock must defer after its deadline')
                self.assertLess(__import__('time').monotonic() - started, 1.0)

    def test_process_crash_releases_slot_for_worker_restart(self):
        with tempfile.TemporaryDirectory() as temp:
            lock_path = Path(temp) / 'heavy-work.lock'
            script = "import os,sys; from pathlib import Path; from core.heavy_work import heavy_work_slot; p=Path(sys.argv[1]);\nwith heavy_work_slot(p,blocking=True): os._exit(0)\n"
            result = subprocess.run([sys.executable, '-c', script, str(lock_path)],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0)
            with heavy_work_slot(lock_path):
                self.assertTrue(lock_path.exists())


if __name__ == '__main__':
    unittest.main()
