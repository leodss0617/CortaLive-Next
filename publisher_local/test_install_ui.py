import unittest
from publisher_local.install_ui import FILES


class PublisherInstallerTests(unittest.TestCase):
    def test_backup_install_and_rollback_manifest_covers_shared_heavy_work(self):
        self.assertIn('core/heavy_work.py', FILES)
        self.assertIn('core/resource_mode.py', FILES)
        self.assertIn('publisher_local/context_worker.py', FILES)
        self.assertIn('publisher_local/context_audio.py', FILES)
        self.assertIn('publisher_local/local_writer.py', FILES)


if __name__ == '__main__':
    unittest.main()
