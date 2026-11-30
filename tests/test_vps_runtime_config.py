import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


class VpsRuntimeConfigTests(unittest.TestCase):
    def test_publisher_uses_per_installation_source_and_private_home(self):
        code = "from publisher_local.queue_local import SOURCE,HOME; print(SOURCE); print(HOME)"
        env = dict(os.environ, CORTALIVE_DATA="/var/lib/cortalive", CORTALIVE_PUBLISHER_HOME="/var/lib/cortalive/publisher")
        out = subprocess.check_output([sys.executable, "-c", code], cwd=ROOT, env=env, text=True).splitlines()
        self.assertEqual(out, ["/var/lib/cortalive", "/var/lib/cortalive/publisher"])

    def test_gemini_secret_path_uses_selected_publisher_home(self):
        from publisher_local import gemini_api
        with patch.dict(os.environ, {"CORTALIVE_PUBLISHER_HOME": "/var/lib/cortalive/publisher"}):
            self.assertEqual(gemini_api.secret_path(), Path("/var/lib/cortalive/publisher/gemini-private.json"))

    def test_context_and_publication_workers_are_separate_managed_services(self):
        for name in ("cortalive-context.service", "cortalive-publisher.service"):
            text = (ROOT / "deploy/systemd" / name).read_text()
            self.assertIn("User=cortalive", text)
            self.assertIn("CORTALIVE_PUBLISHER_HOME=/var/lib/cortalive/publisher", text)
            self.assertIn("Slice=cortalive.slice", text)


if __name__ == "__main__":
    unittest.main()
