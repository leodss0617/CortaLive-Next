import hashlib
import tempfile
import unittest
from pathlib import Path
import io
import json
import sqlite3
import tarfile
from unittest.mock import patch

from publisher_local import local_multimodal as mm


class LocalMultimodalPilotTests(unittest.TestCase):
    def test_pilot_is_disabled_without_explicit_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            self.assertFalse(mm.pilot_enabled(home))
            (home / 'llama-mtmd.pilot').touch()
            (home / 'bin').mkdir()
            binary = home / 'bin' / 'llama-mtmd-cli'
            binary.write_bytes(b'placeholder')
            binary.chmod(0o700)
            self.assertTrue(mm.pilot_enabled(home))

    def test_idle_gate_requires_real_source_counts_and_authenticated_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'source'
            source.mkdir()
            with sqlite3.connect(source / 'next.sqlite3') as db:
                db.execute('CREATE TABLE jobs(state TEXT)')
                db.execute('CREATE TABLE marks(status TEXT)')
            db.close()
            idle_status = {
                'jobs': [], 'clips': [], 'marks': [], 'channels': [], 'engine_online': True,
                'channel_detection': {}, 'total_clips': 0, 'max_streams': 3,
                'active_captures': 0,
                'render': {'current': {'kind': None, 'task_id': None, 'job_id': None,
                                       'progress': 0, 'note': '', 'cancelable': False,
                                       'cancel_requested': False},
                           'queued': 0, 'manual_queued': 0, 'tasks': []},
            }
            self.assertTrue(mm.runtime_idle(source, lambda: idle_status))
            with sqlite3.connect(source / 'next.sqlite3') as db:
                db.execute("INSERT INTO jobs VALUES('CAPTURING')")
            db.close()
            self.assertFalse(mm.runtime_idle(source, lambda: idle_status))
            self.assertFalse(mm.runtime_idle(source, lambda: {**idle_status, 'active_captures': 1}))
            self.assertFalse(mm.runtime_idle(source, lambda: None))

    def test_model_paths_name_the_official_matching_smolvlm2_q8_artifacts(self):
        self.assertEqual(mm.MODEL.name, 'SmolVLM2-500M-Video-Instruct-Q8_0.gguf')
        self.assertEqual(mm.MMPROJ.name, 'mmproj-SmolVLM2-500M-Video-Instruct-Q8_0.gguf')
        self.assertEqual(mm.MIN_AVAILABLE_KB, 4_000_000)
        self.assertEqual(mm.BENCHMARK_ABORT_FLOOR_KB, 2_000_000)

    def test_synthetic_benchmark_is_one_image_and_keeps_runtime_guards(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            binary = home / 'bin/llama-mtmd-cli'
            model = home / 'models/SmolVLM2-500M-Video-Instruct-Q8_0.gguf'
            mmproj = home / 'models/mmproj-SmolVLM2-500M-Video-Instruct-Q8_0.gguf'
            for path in (binary, model, mmproj):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            binary.chmod(0o700)
            meminfo = home / 'meminfo'
            meminfo.write_text('MemAvailable: 4500000 kB\n')
            calls = []

            def runner(command, timeout, check):
                check()
                calls.append((command, timeout))
                image = Path(command[command.index('--image') + 1])
                self.assertLessEqual(image.stat().st_size, 16_384)
                self.assertTrue(image.read_bytes().startswith(b'\x89PNG\r\n\x1a\n'))
                return 'synthetic result'

            result = mm.benchmark_synthetic(
                home, meminfo=meminfo, idle_check=lambda: True, runner=runner)
            self.assertEqual(result['output'], 'synthetic result')
            self.assertEqual(result['min_available_kb'], 4500000)
            self.assertEqual(len(calls), 1)
            command, timeout = calls[0]
            self.assertEqual(timeout, mm.BENCHMARK_TIMEOUT)
            self.assertIn(str(model), command)
            self.assertIn(str(mmproj), command)
            self.assertIn('--no-mmproj-offload', command)
            self.assertIn('-n', command)

    def test_synthetic_benchmark_aborts_below_start_memory_guard_before_launch(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            meminfo = home / 'meminfo'
            meminfo.write_text('MemAvailable: 2400000 kB\n')
            launched = []
            with self.assertRaisesRegex(RuntimeError, 'memória'):
                mm.benchmark_synthetic(home, meminfo=meminfo,
                                       idle_check=lambda: True,
                                       runner=lambda *args: launched.append(args))
            self.assertEqual(launched, [])

    def test_synthetic_benchmark_aborts_if_memory_crosses_reserve_during_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            binary = home / 'bin/llama-mtmd-cli'
            model = home / 'models/SmolVLM2-500M-Video-Instruct-Q8_0.gguf'
            mmproj = home / 'models/mmproj-SmolVLM2-500M-Video-Instruct-Q8_0.gguf'
            for path in (binary, model, mmproj):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            binary.chmod(0o700)
            meminfo = home / 'meminfo'
            meminfo.write_text('MemAvailable: 4500000 kB\n')

            def runner(command, timeout, check):
                meminfo.write_text('MemAvailable: 1900000 kB\n')
                check()
                self.fail('runner passed after memory reserve was crossed')

            with self.assertRaisesRegex(RuntimeError, 'limite de memória'):
                mm.benchmark_synthetic(home, meminfo=meminfo,
                                       idle_check=lambda: True, runner=runner)

    def test_internal_checksum_mismatch_rejects_archive_before_install(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / 'publisher'
            elf = bytearray(64)
            elf[:4] = b'\x7fELF'
            elf[4:6] = bytes([2, 1])
            elf[18:20] = (183).to_bytes(2, 'little')
            files = {'llama-mtmd-cli': bytes(elf),
                     'BUILD-INFO.txt': b'ABI: arm64-v8a\nMinimum API: android-28\n',
                     'DEPENDENCIES.txt': b'none\n', 'LICENSE': b'license\n',
                     'SHA256SUMS': (b'0' * 64 + b'  llama-mtmd-cli\n')}
            stream = io.BytesIO()
            with tarfile.open(fileobj=stream, mode='w:gz') as archive:
                for name, data in files.items():
                    info = tarfile.TarInfo(name)
                    info.size = len(data)
                    archive.addfile(info, io.BytesIO(data))
            bundle = stream.getvalue()
            checksum = (hashlib.sha256(bundle).hexdigest()
                        + '  llama-mtmd-android-arm64.tar.gz\n').encode()
            with self.assertRaisesRegex(ValueError, 'checksum do pacote'):
                mm.install_bundle(home, bundle, checksum, sdk_api=35, machine='aarch64')
            self.assertFalse(home.exists())

    def test_mock_runtime_gets_only_three_sequential_frames_and_no_real_inference_claim(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            video = root / 'clip.mp4'
            video.touch()
            for path in (root / 'bin/llama-mtmd-cli', root / 'model.gguf', root / 'mmproj.gguf'):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            calls = []

            def runner(command, timeout, check):
                calls.append((command, timeout))
                if 'ffmpeg' in command:
                    pattern = command[-1]
                    for index in (1, 2, 3):
                        Path(pattern.replace('%02d', f'{index:02d}')).touch()
                    return ''
                check()
                return f'mock-output-{len(calls)}'

            results = mm.infer_frames(
                video, root, root / 'bin/llama-mtmd-cli', root / 'model.gguf',
                root / 'mmproj.gguf', runner=runner, check=lambda: None)
            self.assertEqual(len(results), 3)
            self.assertEqual(list(results),
                             ['mock-output-2', 'mock-output-3', 'mock-output-4'])
            self.assertEqual(sum(any('llama-mtmd-cli' in arg for arg in cmd) for cmd, _ in calls), 3)
            self.assertTrue(all(timeout <= mm.INFERENCE_TIMEOUT for _, timeout in calls))
            for command, _ in calls[1:]:
                self.assertIn('--mmproj', command)
                self.assertIn('--image', command)
                self.assertIn('--no-mmproj-offload', command)
                self.assertIn('-n', command)

    def test_installer_rejects_existing_binary_and_accepts_only_arm64_elf(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            existing = home / 'bin/llama-mtmd-cli'
            existing.parent.mkdir()
            existing.write_bytes(b'user binary')
            with self.assertRaises(FileExistsError):
                mm.install_bundle(home, b'', b'', sdk_api=35, machine='aarch64')
            self.assertEqual(existing.read_bytes(), b'user binary')
            self.assertFalse(mm.elf_is_arm64(b'not-elf'))

    def test_installer_validates_archive_and_uninstalls_only_its_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / 'publisher'
            elf = bytearray(64)
            elf[:4] = b'\x7fELF'
            elf[4:6] = bytes([2, 1])
            elf[18:20] = (183).to_bytes(2, 'little')
            files = {'llama-mtmd-cli': bytes(elf),
                     'BUILD-INFO.txt': b'ABI: arm64-v8a\nMinimum API: android-28\n',
                     'DEPENDENCIES.txt': b'none\n', 'LICENSE': b'license\n'}
            files['SHA256SUMS'] = (hashlib.sha256(files['llama-mtmd-cli']).hexdigest()
                                   + '  llama-mtmd-cli\n').encode()
            stream = io.BytesIO()
            with tarfile.open(fileobj=stream, mode='w:gz') as archive:
                for name, data in files.items():
                    info = tarfile.TarInfo(name)
                    info.size = len(data)
                    archive.addfile(info, io.BytesIO(data))
            bundle = stream.getvalue()
            checksum = (hashlib.sha256(bundle).hexdigest()
                        + '  llama-mtmd-android-arm64.tar.gz\n').encode()
            with self.assertRaises(ValueError):
                mm.install_bundle(home, bundle, checksum, sdk_api=27, machine='aarch64')
            with self.assertRaises(ValueError):
                mm.install_bundle(home, bundle, b'0' * 64 + b'  llama-mtmd-android-arm64.tar.gz',
                                  sdk_api=35, machine='aarch64')
            self.assertFalse((home / 'bin/llama-mtmd-cli').exists())
            installed = mm.install_bundle(home, bundle, checksum, sdk_api=35, machine='aarch64')
            self.assertEqual(installed, home / 'bin/llama-mtmd-cli')
            self.assertTrue(installed.exists())
            installed.write_bytes(b'changed by someone else')
            with self.assertRaises(ValueError):
                mm.uninstall_bundle(home)
            self.assertTrue(installed.exists())
            installed.write_bytes(bytes(elf))
            self.assertEqual(mm.uninstall_bundle(home), 1)
            self.assertFalse(installed.exists())
            self.assertFalse((home / 'llama-mtmd-installed.json').exists())


if __name__ == '__main__':
    unittest.main()
