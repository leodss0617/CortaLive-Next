import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class WatchdogDescriptorIsolationTests(unittest.TestCase):
    def test_watchdog_closes_its_lock_descriptor_for_long_lived_children(self):
        script = (ROOT / 'scripts/termux-watchdog.sh').read_text(encoding='utf-8')
        for command in (
            'termux-server.sh" start',
            'start-codespaces-control.sh"',
            'export-watcher.sh" start',
            'context_service.sh" ensure',
        ):
            with self.subTest(command=command):
                line = next(line for line in script.splitlines() if command in line)
                self.assertIn('8>&-', line)

    def test_export_watcher_closes_inherited_lock_descriptor_in_its_loop(self):
        script = (ROOT / 'scripts/export-watcher.sh').read_text(encoding='utf-8')
        self.assertIn('nohup bash "$0" loop 8>&-', script)


if __name__ == '__main__':
    unittest.main()
