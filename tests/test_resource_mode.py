import json
import tempfile
import threading
import unittest
from pathlib import Path

from core.resource_mode import ResourceMode, parse_meminfo


class ResourceModeTests(unittest.TestCase):
    def test_meminfo_keeps_physical_ram_and_swap_separate(self):
        values = parse_meminfo('MemTotal: 8000000 kB\nMemAvailable: 2100000 kB\nSwapTotal: 8000000 kB\nSwapFree: 5300000 kB\n')
        self.assertEqual(values['ram_total_kb'], 8000000)
        self.assertEqual(values['ram_available_kb'], 2100000)
        self.assertEqual(values['swap_total_kb'], 8000000)
        self.assertEqual(values['swap_free_kb'], 5300000)

    def test_mode_defaults_off_and_safe_mode_is_owned_and_persistent(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'mode.json'
            mode = ResourceMode(path, memory_reader=lambda: {'ram_total_kb': 8_000_000, 'ram_available_kb': 5_000_000, 'swap_total_kb': 8_000_000, 'swap_free_kb': 8_000_000})
            self.assertFalse(mode.snapshot()['enabled'])
            mode.configure(enabled=True, safe_optimization=True)
            restored = ResourceMode(path, memory_reader=lambda: {})
            self.assertTrue(restored.snapshot()['enabled'])
            self.assertTrue(restored.snapshot()['safe_optimization'])
            restored.configure(enabled=False, safe_optimization=False)
            self.assertFalse(json.loads(path.read_text())['enabled'])

    def test_failed_persistence_does_not_publish_uncommitted_settings(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'mode.json'
            mode = ResourceMode(path, memory_reader=lambda: {'ram_total_kb': 8_000_000, 'ram_available_kb': 5_000_000})
            mode.configure(enabled=True, safe_optimization=False)
            with patch.object(Path, 'write_text', side_effect=OSError('disk unavailable')):
                with self.assertRaisesRegex(OSError, 'disk unavailable'):
                    mode.configure(enabled=False, safe_optimization=False)
            self.assertTrue(mode.snapshot()['enabled'])
            self.assertTrue(json.loads(path.read_text())['enabled'])

    def test_low_memory_defers_and_hysteresis_resumes_only_above_resume_threshold(self):
        current = {'ram_total_kb': 8_000_000, 'ram_available_kb': 1_400_000, 'swap_total_kb': 8_000_000, 'swap_free_kb': 5_000_000}
        with tempfile.TemporaryDirectory() as temp:
            mode = ResourceMode(Path(temp) / 'mode.json', memory_reader=lambda: dict(current))
            mode.configure(enabled=True)
            self.assertFalse(mode.admit_work())
            current['ram_available_kb'] = 1_900_000
            self.assertFalse(mode.admit_work())
            current['ram_available_kb'] = 2_200_000
            self.assertTrue(mode.admit_work())
            self.assertIsNone(mode.snapshot()['deferred_reason'])

    def test_unknown_memory_fails_open_and_cancelable_wait_returns(self):
        with tempfile.TemporaryDirectory() as temp:
            mode = ResourceMode(Path(temp) / 'mode.json', memory_reader=lambda: {})
            mode.configure(enabled=True)
            self.assertTrue(mode.admit_work())
            event = threading.Event(); event.set()
            self.assertFalse(mode.wait_until_ready(event, timeout=1))

    def test_process_telemetry_sums_only_engine_and_descendants(self):
        from core.resource_mode import own_process_memory
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            for pid,ppid,rss,pss in ((10,1,100,80),(11,10,50,40),(12,1,900,700)):
                folder=root/str(pid);folder.mkdir()
                (folder/'stat').write_text(f'{pid} (private-name) S {ppid} 0 0')
                (folder/'status').write_text(f'Name:	ignored\nVmRSS:	{rss} kB\n')
                (folder/'smaps_rollup').write_text(f'Pss:	{pss} kB\n')
            values=own_process_memory(root,root_pid=10)
        self.assertEqual(values,{'process_count':2,'rss_kb':150,'pss_kb':120})

    def test_synthetic_resource_exercise_defers_then_resumes_without_touching_swap(self):
        current={'ram_total_kb':8_000_000,'ram_available_kb':1_300_000,'swap_total_kb':8_000_000,'swap_free_kb':5_000_000}
        with tempfile.TemporaryDirectory() as temp:
            mode=ResourceMode(Path(temp)/'mode.json',memory_reader=lambda:dict(current))
            before=mode.snapshot();mode.configure(enabled=True)
            deferred=mode.admit_work();current['ram_available_kb']=2_200_000
            resumed=mode.admit_work();after=mode.snapshot()
        self.assertFalse(deferred);self.assertTrue(resumed)
        self.assertEqual(before['swap_free_kb'],after['swap_free_kb'])
        self.assertEqual(after['ram_available_kb'],2_200_000)

    def test_capture_path_never_uses_resource_gate(self):
        capture=(Path(__file__).resolve().parents[1]/'core/capture_v26.py').read_text()
        self.assertNotIn('RESOURCE_MODE',capture)
        self.assertIn('render_pending_marks',capture)

    def test_unavailable_proc_memory_parses_as_unknown_not_swap_as_ram(self):
        values = parse_meminfo('SwapTotal: 8000000 kB\nSwapFree: 7000000 kB\n')
        self.assertIsNone(values['ram_available_kb'])
        self.assertEqual(values['swap_free_kb'], 7000000)


if __name__ == '__main__':
    unittest.main()
