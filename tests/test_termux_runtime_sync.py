import ast
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import termux_runtime_sync as sync


class RuntimeSyncTests(unittest.TestCase):
    def test_runtime_manifest_includes_resource_mode_and_settings_assets(self):
        for relative in ('core/resource_mode.py', 'web/index.html', 'web/style.css'):
            self.assertIn(relative, sync.RUNTIME_FILES)

    def test_official_runtime_updater_preflight_python_is_valid(self):
        script = (Path(__file__).parents[1] / 'scripts/update-termux-runtime.sh').read_text()
        marker = """python - "$DATA" "$SYNC" <<'PY'\n"""
        source = script.split(marker, 1)[1].split('\nPY\n', 1)[0]
        ast.parse(source)

    def test_web_monitor_presentation_is_in_the_installed_runtime_manifest(self):
        self.assertIn('web/app.js', sync.RUNTIME_FILES)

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

    def test_release_contract_rejects_competing_parameter(self):
        engine = """def ffmpeg_filter(src, layout_mode='auto', focus_tracks=None, duration=1, start=0, face_track=None):\n    return 1\ndef render_clip():\n    return ffmpeg_filter('x', layout_mode='single', focus_tracks=[], duration=1, start=0, face_track=None)\n"""
        layout = """def filter_graph(source, layout_mode='auto', focus_tracks=None, duration=1, start=0, face_track=None):\n    return ''\n"""
        sync.verify_contract(engine, layout)
        with self.assertRaisesRegex(ValueError, "incompatível"):
            sync.verify_contract(engine.replace("face_track=None):", "face_track=None, single_camera=False):"), layout)


if __name__ == "__main__":
    unittest.main()
