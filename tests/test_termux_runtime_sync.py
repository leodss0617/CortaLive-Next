import ast
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import termux_runtime_sync as sync


class RuntimeSyncTests(unittest.TestCase):
    def test_brand_generator_creates_icon_only_assets_without_platform_labels(self):
        script=(Path(__file__).parents[1] / 'scripts/build-brand-strip.py').read_text()
        self.assertIn('platform_icons.png',script)
        self.assertNotIn("text='KICK'",script)
        self.assertNotIn("text='TIKTOK'",script)
        self.assertNotIn("text='TWITCH'",script)

    def test_official_runtime_updater_preflight_python_is_valid(self):
        script = (Path(__file__).parents[1] / 'scripts/update-termux-runtime.sh').read_text()
        marker = """python - "$DATA" "$SYNC" <<'PY'\n"""
        source = script.split(marker, 1)[1].split('\nPY\n', 1)[0]
        ast.parse(source)

    def test_resource_mode_and_complete_settings_ui_are_in_runtime_manifest(self):
        for relative in ('core/heavy_work.py', 'core/resource_mode.py', 'web/app.js', 'web/index.html', 'web/style.css', 'assets/platform_icons.png'):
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
