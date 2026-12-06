import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class UbuntuInstallerTests(unittest.TestCase):
    def test_installer_and_service_template_exist(self):
        installer = ROOT / "scripts/install-ubuntu.sh"
        unit = ROOT / "deploy/systemd/cortalive.service"
        self.assertTrue(installer.is_file())
        self.assertTrue(unit.is_file())
        self.assertTrue((ROOT / "deploy/systemd/cortalive.slice").is_file())
        self.assertIn("CORTALIVE_DOMAIN", installer.read_text())

    def test_service_runs_unprivileged_with_separate_persistent_data(self):
        unit = (ROOT / "deploy/systemd/cortalive.service").read_text()
        self.assertIn("User=cortalive", unit)
        self.assertIn("CORTALIVE_DATA=/var/lib/cortalive", unit)
        self.assertIn("--host 127.0.0.1", unit)
        self.assertIn("Slice=cortalive.slice", unit)
        limits = (ROOT / "deploy/systemd/cortalive.slice").read_text()
        self.assertIn("MemoryMax=1600M", limits)
        self.assertIn("CPUQuota=180%", limits)

    def test_python_314_audio_dependencies_are_pinned_for_wheels(self):
        requirements = (ROOT / "publisher_local/requirements-vps.txt").read_text()
        for pin in ("faster-whisper==1.2.1", "av==17.0.0", "ctranslate2==4.8.4", "onnxruntime==1.24.4"):
            self.assertIn(pin, requirements)
        self.assertIn("python3 -c", (ROOT / "scripts/install-ubuntu.sh").read_text())

    def test_restricted_umask_venv_is_usable_before_release_switch(self):
        installer=(ROOT/"scripts/install-ubuntu.sh").read_text()
        for expected in ("chgrp -hR cortalive", "find \"$release/.venv\" -type d", "runuser -u cortalive -- \"$release/.venv/bin/python\" --version", "runtime_revision.txt"):
            self.assertIn(expected,installer)
        self.assertLess(installer.index("runuser -u cortalive"),installer.index('mv -Tf /opt/cortalive/current.next /opt/cortalive/current'))

    def test_installer_reuses_existing_swap_instead_of_adding_another_4gb_file(self):
        installer = (ROOT / "scripts/install-ubuntu.sh").read_text()
        self.assertIn("SwapTotal:", installer)
        self.assertNotIn("/swapfile-cortalive", installer)

    def test_https_proxy_sessions_use_secure_cookie_flag(self):
        engine = (ROOT / "core/engine.py").read_text()
        self.assertIn("X-Forwarded-Proto", engine)
        self.assertIn("; Secure", engine)

    def test_deployment_notes_warn_about_private_credentials_and_no_auto_transfer(self):
        docs = (ROOT / "docs/vps-ubuntu.md").read_text()
        self.assertIn("não copie o token", docs.lower())
        self.assertIn("não migra", docs.lower())
        self.assertIn("HTTPS", docs)
        self.assertIn("read -r -s", docs)
        self.assertIn("/var/lib/cortalive/publisher/zernio.key", docs)


if __name__ == "__main__":
    unittest.main()
