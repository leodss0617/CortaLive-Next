from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class TermuxBootTests(unittest.TestCase):
    def test_boot_entry_uses_the_existing_supervisor_and_checks_auth_api(self):
        entry = (ROOT / 'scripts/termux-boot-entry.sh').read_text()
        self.assertIn('HOME_DIR="/data/data/com.termux/files/home"', entry)
        self.assertIn('ROOT_DIR="$HOME_DIR/CortaLive-Next"', entry)
        self.assertIn('termux-server.sh" start', entry)
        self.assertIn('http://127.0.0.1:8766/health', entry)
        self.assertIn("/api/status", entry)
        self.assertIn("token.txt", entry)
        self.assertNotIn('python -m core.engine', entry)
        self.assertIn('DATA_DIR="$HOME_DIR/.cortalive-termux"', entry)
        self.assertIn('LOG_FILE="$DATA_DIR/boot.log"', entry)

    def test_installer_backs_up_existing_entries_and_sets_executable_permissions(self):
        installer = (ROOT / 'scripts/install-termux-boot.sh').read_text()
        self.assertIn('cp -a "$BOOT_DIR/." "$BACKUP_DIR/"', installer)
        self.assertIn('chmod 700 "$TEMP_TARGET"', installer)
        self.assertIn('90-cortalive', installer)
        self.assertIn('termux-boot-entry.sh', installer)

    def test_legacy_setup_entry_delegates_to_the_single_installer(self):
        source = (ROOT / 'scripts/setup-termux-boot.sh').read_text()
        self.assertIn('install-termux-boot.sh', source)
        self.assertNotIn('30-cortalive.sh', source)

    def test_reboot_documentation_does_not_claim_a_physical_reboot_was_tested(self):
        doc = (ROOT / 'docs/termux-boot.md').read_text()
        self.assertIn('reinício físico', doc)
        self.assertIn('consumo de bateria', doc)
        self.assertIn('/health', doc)

    def test_long_running_services_detach_and_recover_stale_pid_files(self):
        server = (ROOT / 'scripts/termux-server.sh').read_text()
        watchdog = (ROOT / 'scripts/termux-watchdog.sh').read_text()
        for source in (server, watchdog):
            self.assertIn('setsid', source)
            self.assertIn('flock', source)
            self.assertIn('obsoleto', source.lower())
        self.assertIn('server.lock', server)
        self.assertIn('watchdog.lock', watchdog)


if __name__ == '__main__':
    unittest.main()
