import ast
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import termux_runtime_sync as sync


class RuntimeSyncTests(unittest.TestCase):
    def test_official_runtime_updater_preflight_python_is_valid(self):
        script = (Path(__file__).parents[1] / 'scripts/update-termux-runtime.sh').read_text()
        marker = """python - "$DATA" "$SYNC" "$PUBLISHER_DATA" <<'PY'\n"""
        source = script.split(marker, 1)[1].split('\nPY\n', 1)[0]
        ast.parse(source)

    def test_resource_mode_and_complete_settings_ui_are_in_runtime_manifest(self):
        for relative in ('core/heavy_work.py', 'core/resource_mode.py', 'web/app.js', 'web/index.html', 'web/style.css'):
            with self.subTest(relative=relative):
                self.assertIn(relative, sync.RUNTIME_FILES)

    def tree(self, root, label):
        for relative in sync.RUNTIME_FILES:
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(label + ":" + relative, encoding="utf-8")

    def test_backup_install_and_simulated_rollback(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            live, stage, backups = root / "live", root / "stage", root / "backups"
            live.mkdir(); stage.mkdir(); backups.mkdir()
            self.tree(live, "old"); self.tree(stage, "new")
            backup = sync.backup(live, backups)
            original_replace = sync._replace
            calls = 0

            def fail_after_first(source, target):
                nonlocal calls
                calls += 1
                if calls == 2:
                    raise OSError("simulated interrupted copy")
                original_replace(source, target)

            with patch.object(sync, "_replace", side_effect=fail_after_first):
                with self.assertRaisesRegex(OSError, "simulated"):
                    sync.install(stage, live, backup)
            for relative in sync.RUNTIME_FILES:
                self.assertEqual((live / relative).read_text(), "old:" + relative)

    def test_missing_resource_mode_rolls_back_as_absent_after_interrupted_install(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            live, stage, backups = root / "live", root / "stage", root / "backups"
            live.mkdir(); stage.mkdir(); backups.mkdir()
            self.tree(live, "old")
            self.tree(stage, "new")
            (live / "core/heavy_work.py").unlink(missing_ok=True)
            (live / "core/resource_mode.py").unlink()
            backup = sync.backup(live, backups)
            sync.install(stage, live, backup)
            self.assertTrue((live / "core/heavy_work.py").is_file())
            self.assertTrue((live / "core/resource_mode.py").is_file())
            sync.rollback(live, backup)
            self.assertFalse((live / "core/heavy_work.py").exists())
            self.assertFalse((live / "core/resource_mode.py").exists())
            self.assertEqual((live / "core/engine.py").read_text(), "old:core/engine.py")

    def test_backup_registers_missing_275_runtime_modules_and_rollback_removes_them(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            live, stage, backups = root / "live", root / "stage", root / "backups"
            live.mkdir(); stage.mkdir(); backups.mkdir()
            self.tree(live, "2.7.5"); self.tree(stage, "2.8.0")
            missing = (
                "publisher_local/__init__.py", "publisher_local/hybrid_client.py",
                "publisher_local/hybrid_remote.py", "publisher_local/hybrid_sync.py",
                "publisher_local/hybrid_sync_worker.py", "core/disk_guard.py",
            )
            for relative in missing:
                (live / relative).unlink(missing_ok=True)
            backup = sync.backup(live, backups)
            absent = set((backup / ".absent-runtime-files").read_text().splitlines())
            self.assertTrue(set(missing) <= absent)
            sync.install(stage, live, backup)
            self.assertEqual((live / "core/engine.py").read_text(), "2.8.0:core/engine.py")
            sync.rollback(live, backup)
            for relative in missing:
                self.assertFalse((live / relative).exists(), relative)
            self.assertEqual((live / "core/engine.py").read_text(), "2.7.5:core/engine.py")

    def test_real_runtime_manifest_installs_275_fixture_as_280_and_rolls_back(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);live=root/'live';stage=root/'candidate';backups=root/'backups'
            live.mkdir();backups.mkdir()
            self.tree(live,'2.7.5')
            for relative in sync.OPTIONAL_RUNTIME_FILES:
                (live/relative).unlink(missing_ok=True)
            sync.prepare(Path(__file__).resolve().parents[1],stage)
            backup=sync.backup(live,backups)
            sync.install(stage,live,backup)
            for relative in sync.RUNTIME_FILES:
                self.assertEqual(sync.sha256(live/relative),sync.sha256(stage/relative),relative)
            sync.rollback(live,backup)
            self.assertEqual((live/'core/engine.py').read_text(),'2.7.5:core/engine.py')
            for relative in sync.OPTIONAL_RUNTIME_FILES:
                self.assertFalse((live/relative).exists(),relative)

    def test_updater_requires_explicit_selected_revision_and_supports_clean_local_pin(self):
        script = (Path(__file__).parents[1] / 'scripts/update-termux-runtime.sh').read_text()
        self.assertIn('--revision', script)
        self.assertIn('--local-clean', script)
        self.assertNotIn('git -C "$SYNC" merge --ff-only origin/main', script)
        self.assertIn('if (( ENGINE_WAS_ACTIVE )); then', script)
        self.assertIn('PUBLISHER_ENABLED && CONTEXT_WAS_ACTIVE )); then', script)

    def test_runtime_manifest_includes_transitive_engine_and_publisher_modules(self):
        for relative in (
            "core/disk_guard.py", "publisher_local/hybrid_client.py",
            "publisher_local/hybrid_remote.py", "publisher_local/hybrid_sync.py",
            "publisher_local/hybrid_sync_worker.py",
            "publisher_local/context_service.sh", "publisher_local/requirements-timezone.txt",
        ):
            with self.subTest(relative=relative):
                self.assertIn(relative, sync.RUNTIME_FILES)

    def test_separate_publisher_runtime_backup_install_and_rollback(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);live=root/'publisher';stage=root/'stage';backups=root/'backups'
            live.mkdir();stage.mkdir();backups.mkdir()
            for relative in sync.PUBLISHER_RUNTIME_FILES:
                for folder,label in ((live,'2.7.5'),(stage,'2.8.0')):
                    path=folder/relative;path.parent.mkdir(parents=True,exist_ok=True);path.write_text(label+':'+relative)
            missing=('publisher_local/hybrid_client.py','publisher_local/hybrid_sync.py','publisher_local/hybrid_sync_worker.py')
            for relative in missing:(live/relative).unlink()
            backup=sync.backup(live,backups,'publisher')
            sync.install(stage,live,backup)
            self.assertEqual((live/'publisher_local/context_worker.py').read_text(),'2.8.0:publisher_local/context_worker.py')
            sync.rollback(live,backup)
            self.assertEqual((live/'publisher_local/context_worker.py').read_text(),'2.7.5:publisher_local/context_worker.py')
            self.assertTrue(all(not (live/path).exists() for path in missing))

    def test_rollback_rejects_unknown_absent_path_marker(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            live, backup = root / "live", root / "backup"
            live.mkdir(); backup.mkdir()
            sentinel = root / "keep-me"
            sentinel.write_text("preserve")
            (backup / ".absent-runtime-files").write_text("../keep-me\n")
            with self.assertRaisesRegex(ValueError, "manifesto de ausência inválido"):
                sync.rollback(live, backup)
            self.assertEqual(sentinel.read_text(), "preserve")

    def test_release_contract_rejects_competing_parameter(self):
        engine = """def ffmpeg_filter(src, layout_mode='auto', focus_tracks=None, duration=1, start=0, face_track=None):\n    return 1\ndef render_clip():\n    return ffmpeg_filter('x', layout_mode='single', focus_tracks=[], duration=1, start=0, face_track=None)\n"""
        layout = """def filter_graph(source, layout_mode='auto', focus_tracks=None, duration=1, start=0, face_track=None):\n    return ''\n"""
        sync.verify_contract(engine, layout)
        with self.assertRaisesRegex(ValueError, "incompatível"):
            sync.verify_contract(engine.replace("face_track=None):", "face_track=None, single_camera=False):"), layout)


if __name__ == "__main__":
    unittest.main()
