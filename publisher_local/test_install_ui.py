import unittest
from publisher_local.install_ui import FILES, EXISTING, PREVIOUS_VISUAL, PREVIOUS_RESOURCE_MODE


class PublisherInstallerTests(unittest.TestCase):
    def test_backup_install_and_rollback_manifest_covers_shared_heavy_work(self):
        self.assertIn('core/heavy_work.py', FILES)
        self.assertIn('core/resource_mode.py', FILES)
        self.assertIn('core/render_queue_v28.py', EXISTING)
        self.assertEqual(PREVIOUS_VISUAL, '1b55b9538d45342834a978dee6c8418840ad9ea7')
        self.assertEqual(PREVIOUS_RESOURCE_MODE, '35773d223848664149e8fdd1d30881d70b406da9')
        self.assertIn('publisher_local/context_worker.py', FILES)
        self.assertIn('publisher_local/context_audio.py', FILES)
        self.assertIn('publisher_local/local_writer.py', FILES)
        self.assertIn('publisher_local/local_title_derivation.py', FILES)


if __name__ == '__main__':
    unittest.main()
