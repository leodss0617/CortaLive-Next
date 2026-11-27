import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from core.heavy_work import WorkUnavailable, heavy_work_slot


class HeavyWorkTests(unittest.TestCase):
    def test_low_physical_memory_defers_before_creating_lock(self):
        with tempfile.TemporaryDirectory() as temp:
            lock_path = Path(temp) / 'heavy-work.lock'
            with self.assertRaises(WorkUnavailable):
                with heavy_work_slot(lock_path, min_available_kb=2_500_000,
                                     memory_reader=lambda: 900_000):
                    self.fail('inference slot must remain closed on low RAM')
            self.assertFalse(lock_path.exists())

    def test_engine_and_publisher_share_lock_across_processes(self):
        with tempfile.TemporaryDirectory() as temp:
            lock_path = Path(temp) / 'heavy-work.lock'
            script = "import sys; from pathlib import Path; from core.heavy_work import WorkUnavailable, heavy_work_slot; p=Path(sys.argv[1]);\ntry:\n with heavy_work_slot(p): print('acquired')\nexcept WorkUnavailable: print('deferred')\n"
            with heavy_work_slot(lock_path, blocking=True):
                result = subprocess.run([sys.executable, '-c', script, str(lock_path)],
                                        capture_output=True, text=True, check=True)
                self.assertEqual(result.stdout.strip(), 'deferred')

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
