import json
import tempfile
import threading
import unittest
from pathlib import Path

from core.resource_mode import ResourceMode, parse_meminfo, read_cgroup_v2_memory


class ResourceModeTests(unittest.TestCase):
    def test_meminfo_keeps_physical_ram_and_swap_separate(self):
        values = parse_meminfo('MemTotal: 8000000 kB\nMemAvailable: 2100000 kB\nSwapTotal: 8000000 kB\nSwapFree: 5300000 kB\n')
        self.assertEqual(values['ram_total_kb'], 8000000)
        self.assertEqual(values['ram_available_kb'], 2100000)
        self.assertEqual(values['swap_total_kb'], 8000000)
        self.assertEqual(values['swap_free_kb'], 5300000)

    def test_cgroup_v2_limits_reduce_effective_memory_available(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);proc=root/'proc';cg=root/'cgroup'
            proc.mkdir();(proc/'self').mkdir()
            (proc/'self'/'cgroup').write_text('0::/system.slice/cortalive.service\n')
            service=cg/'system.slice'/'cortalive.service';service.mkdir(parents=True)
            (service/'memory.max').write_text('2147483648')
            (service/'memory.current').write_text('1610612736')
            (service/'memory.swap.max').write_text('4294967296')
            (service/'memory.swap.current').write_text('536870912')
            values=read_cgroup_v2_memory(proc_root=proc,cgroup_root=cg)
        self.assertEqual(values['cgroup_memory_limit_kb'],2_097_152)
        self.assertEqual(values['cgroup_memory_available_kb'],524_288)
        self.assertEqual(values['cgroup_swap_limit_kb'],4_194_304)
        self.assertEqual(values['cgroup_swap_free_kb'],3_670_016)

    def test_cgroup_pressure_is_used_even_when_host_memory_looks_free(self):
        telemetry={'ram_total_kb':8_000_000,'ram_available_kb':7_000_000,
                   'swap_total_kb':4_000_000,'swap_free_kb':3_500_000,
                   'cgroup_memory_limit_kb':2_097_152,
                   'cgroup_memory_available_kb':700_000,
                   'cgroup_swap_limit_kb':4_194_304,
                   'cgroup_swap_free_kb':3_670_016}
        with tempfile.TemporaryDirectory() as temp:
            mode=ResourceMode(Path(temp)/'mode.json',memory_reader=lambda:dict(telemetry))
            mode.configure(enabled=True)
            state=mode.snapshot()
        self.assertEqual(state['pressure'],'high')
        self.assertEqual(state['ram_available_kb'],7_000_000)
        self.assertEqual(state['cgroup_memory_available_kb'],700_000)
        self.assertIn('cgroup',state['deferred_reason'].lower())

    def test_wait_without_explicit_timeout_stops_after_default_deadline(self):
        now = [0.0]

        class AdvancingEvent:
            def is_set(self):
                return False

            def wait(self, seconds):
                now[0] += seconds
                return False

        with tempfile.TemporaryDirectory() as temp:
            mode = ResourceMode(
                Path(temp) / 'mode.json',
                memory_reader=lambda: {
                    'ram_total_kb': 8_000_000,
                    'ram_available_kb': 500_000,
                },
                monotonic=lambda: now[0],
                sample_interval=1,
            )
            mode.configure(enabled=True)
            self.assertFalse(mode.wait_until_ready(AdvancingEvent()))
        self.assertEqual(now[0], 30.0)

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
        now = [0.0]
        with tempfile.TemporaryDirectory() as temp:
            mode = ResourceMode(Path(temp) / 'mode.json', memory_reader=lambda: dict(current), monotonic=lambda: now[0], sample_interval=1)
            mode.configure(enabled=True)
            self.assertFalse(mode.admit_work())
            now[0] = 1; current['ram_available_kb'] = 1_900_000
            self.assertFalse(mode.admit_work())
            now[0] = 2; current['ram_available_kb'] = 2_200_000
            self.assertTrue(mode.admit_work())
            self.assertIsNone(mode.snapshot()['deferred_reason'])

    def test_unknown_memory_fails_closed_and_cancelable_wait_returns(self):
        with tempfile.TemporaryDirectory() as temp:
            mode = ResourceMode(Path(temp) / 'mode.json', memory_reader=lambda: {})
            mode.configure(enabled=True)
            self.assertFalse(mode.admit_work())
            self.assertEqual(mode.snapshot()['pressure'], 'unavailable')
            event = threading.Event(); event.set()
            self.assertFalse(mode.wait_until_ready(event, timeout=1))

    def test_process_telemetry_sums_only_engine_and_descendants(self):
        from core.resource_mode import own_process_memory
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for pid, ppid, rss, pss in ((10, 1, 100, 80), (11, 10, 50, 40), (12, 1, 900, 700)):
                folder = root / str(pid)
                folder.mkdir()
                (folder / 'stat').write_text(f'{pid} (private-name) S {ppid} 0 0')
                task = folder / 'task' / str(pid)
                task.mkdir(parents=True)
                (task / 'children').write_text('11' if pid == 10 else '')
                (folder / 'status').write_text(f'Name: ignored\nVmRSS: {rss} kB\nVmSwap: {pid} kB\n')
                (folder / 'smaps_rollup').write_text(f'Pss: {pss} kB\n')
            values = own_process_memory(root, root_pid=10)
        self.assertEqual(values, {'process_count': 2, 'rss_kb': 150, 'pss_kb': 120, 'swap_kb': 21})

    def test_synthetic_resource_exercise_defers_then_resumes_without_touching_swap(self):
        current={'ram_total_kb':8_000_000,'ram_available_kb':1_300_000,'swap_total_kb':8_000_000,'swap_free_kb':5_000_000}
        now=[0.0]
        with tempfile.TemporaryDirectory() as temp:
            mode=ResourceMode(Path(temp)/'mode.json',memory_reader=lambda:dict(current),monotonic=lambda:now[0],sample_interval=1)
            before=mode.snapshot();mode.configure(enabled=True)
            deferred=mode.admit_work();now[0]=1;current['ram_available_kb']=2_200_000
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

    def test_low_physical_ram_defers_even_when_swap_is_free(self):
        current = {'ram_total_kb': 8_000_000, 'ram_available_kb': 900_000,
                   'swap_total_kb': 8_000_000, 'swap_free_kb': 7_900_000}
        with tempfile.TemporaryDirectory() as temp:
            mode = ResourceMode(Path(temp) / 'mode.json', memory_reader=lambda: dict(current))
            mode.configure(enabled=True)
            self.assertFalse(mode.admit_work())
            self.assertIn('RAM física', mode.snapshot()['deferred_reason'])

    def test_exhausted_swap_defers_with_physical_ram_available(self):
        current = {'ram_total_kb': 8_000_000, 'ram_available_kb': 5_000_000,
                   'swap_total_kb': 8_000_000, 'swap_free_kb': 100_000}
        with tempfile.TemporaryDirectory() as temp:
            mode = ResourceMode(Path(temp) / 'mode.json', memory_reader=lambda: dict(current))
            mode.configure(enabled=True)
            self.assertFalse(mode.admit_work())
            self.assertEqual(mode.snapshot()['pressure'], 'high')
            self.assertIn('swap', mode.snapshot()['deferred_reason'].lower())

    def test_swap_thrashing_trend_defers_and_hysteresis_requires_recovery(self):
        now = [0.0]
        current = {'ram_total_kb': 8_000_000, 'ram_available_kb': 5_000_000,
                   'swap_total_kb': 8_000_000, 'swap_free_kb': 6_000_000,
                   'pswpin_pages': 0, 'pswpout_pages': 0,
                   'psi_some_avg10': 0.0, 'psi_full_avg10': 0.0}
        with tempfile.TemporaryDirectory() as temp:
            mode = ResourceMode(Path(temp) / 'mode.json', memory_reader=lambda: dict(current),
                                monotonic=lambda: now[0], sample_interval=1)
            mode.configure(enabled=True)
            self.assertTrue(mode.admit_work())
            now[0] = 2.0
            current['pswpout_pages'] = 1000
            self.assertFalse(mode.admit_work())
            self.assertIn('swap', mode.snapshot()['deferred_reason'].lower())
            now[0] = 4.0
            current.update(pswpout_pages=1001, ram_available_kb=5_000_000,
                           swap_free_kb=6_000_000)
            self.assertFalse(mode.admit_work())
            now[0] = 6.0
            current.update(pswpout_pages=1002, psi_some_avg10=0.0, psi_full_avg10=0.0)
            self.assertTrue(mode.admit_work())

    def test_pressure_psi_defers_work_and_recovers_after_hysteresis(self):
        current = {'ram_total_kb': 8_000_000, 'ram_available_kb': 5_000_000,
                   'swap_total_kb': 8_000_000, 'swap_free_kb': 7_000_000,
                   'psi_some_avg10': 45.0, 'psi_full_avg10': 6.0}
        now = [0.0]
        with tempfile.TemporaryDirectory() as temp:
            mode = ResourceMode(Path(temp) / 'mode.json', memory_reader=lambda: dict(current),
                                monotonic=lambda: now[0], sample_interval=1)
            mode.configure(enabled=True)
            self.assertFalse(mode.admit_work())
            self.assertEqual(mode.snapshot()['pressure'], 'high')
            now[0] = 1
            current.update(psi_some_avg10=0.0, psi_full_avg10=0.0)
            self.assertTrue(mode.admit_work())

    def test_disabled_mode_does_not_defer_on_memory_pressure(self):
        with tempfile.TemporaryDirectory() as temp:
            mode = ResourceMode(Path(temp) / 'mode.json', memory_reader=lambda: {})
            self.assertTrue(mode.admit_work())

    def test_pressure_relief_uses_only_supplied_own_cache_callback(self):
        calls = []
        with tempfile.TemporaryDirectory() as temp:
            mode = ResourceMode(Path(temp) / 'mode.json', memory_reader=lambda: {})
            mode.release_idle_caches(lambda: calls.append('own-cache-cleared'))
        self.assertEqual(calls, ['own-cache-cleared'])

    def test_missing_physical_metrics_are_unavailable_and_defer(self):
        with tempfile.TemporaryDirectory() as temp:
            mode = ResourceMode(Path(temp) / 'mode.json', memory_reader=lambda: {
                'swap_total_kb': 8_000_000, 'swap_free_kb': 8_000_000})
            mode.configure(enabled=True)
            self.assertFalse(mode.admit_work())
            self.assertEqual(mode.snapshot()['pressure'], 'unavailable')

    def test_telemetry_parsers_accept_optional_vmstat_and_psi(self):
        from core.resource_mode import parse_pressure, parse_vmstat
        self.assertEqual(parse_vmstat('pswpin 17\npswpout 29\n'),
                         {'pswpin_pages': 17, 'pswpout_pages': 29})
        psi = 'some avg10=2.50 avg60=0.2 avg300=0.0 total=4\nfull avg10=1.25 avg60=0.1 avg300=0.0 total=3\n'
        self.assertEqual(parse_pressure(psi), {'psi_some_avg10': 2.5, 'psi_full_avg10': 1.25})

    def test_mode_setting_changes_are_visible_to_other_process_instances(self):
        current = {'ram_total_kb': 8_000_000, 'ram_available_kb': 900_000,
                   'swap_total_kb': 8_000_000, 'swap_free_kb': 7_000_000}
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'mode.json'
            worker = ResourceMode(path, memory_reader=lambda: dict(current))
            controller = ResourceMode(path, memory_reader=lambda: dict(current))
            controller.configure(enabled=True)
            self.assertFalse(worker.admit_work())
            controller.configure(enabled=False)
            self.assertTrue(worker.admit_work())

    def test_telemetry_cache_avoids_repeated_proc_sampling(self):
        now = [0.0]
        reads = []
        with tempfile.TemporaryDirectory() as temp:
            mode = ResourceMode(Path(temp) / 'mode.json', memory_reader=lambda: reads.append(1) or {
                'ram_total_kb': 8_000_000, 'ram_available_kb': 5_000_000,
                'swap_total_kb': 8_000_000, 'swap_free_kb': 8_000_000},
                process_reader=lambda: {'process_count': 1, 'rss_kb': 1, 'pss_kb': 1, 'swap_kb': 0},
                monotonic=lambda: now[0], sample_interval=5)
            mode.snapshot(); mode.snapshot()
            self.assertEqual(len(reads), 1)
            now[0] = 5
            mode.snapshot()
            self.assertEqual(len(reads), 2)

    def test_concurrent_admission_is_serialized_by_existing_heavy_work_lock(self):
        from core.heavy_work import WorkUnavailable, heavy_work_slot
        with tempfile.TemporaryDirectory() as temp:
            lock = Path(temp) / 'heavy.lock'
            with heavy_work_slot(lock, blocking=False):
                with self.assertRaises(WorkUnavailable):
                    with heavy_work_slot(lock, blocking=False):
                        pass


if __name__ == '__main__':
    unittest.main()
