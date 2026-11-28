import hashlib, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from publisher_local import install_ui
from publisher_local.install_ui import FILES, EXISTING, PREVIOUS_VISUAL, PREVIOUS_RESOURCE_MODE, PREVIOUS_ADAPTIVE_SWAP, PUBLISHER_LOCAL_FREE_RELEASE


class PublisherInstallerTests(unittest.TestCase):
    def test_backup_install_and_rollback_manifest_covers_shared_heavy_work(self):
        self.assertIn('core/heavy_work.py', FILES)
        self.assertIn('core/resource_mode.py', FILES)
        self.assertIn('core/render_queue_v28.py', EXISTING)
        self.assertIn('core/camera_single.py', EXISTING)
        self.assertEqual(install_ui.PREVIOUS_GEMINI_KEY,'12f95709ea5c5e67c8451cc99c8dfb50927b43d1')
        self.assertEqual(PREVIOUS_VISUAL, '1b55b9538d45342834a978dee6c8418840ad9ea7')
        self.assertEqual(PREVIOUS_RESOURCE_MODE, '35773d223848664149e8fdd1d30881d70b406da9')
        self.assertEqual(PREVIOUS_ADAPTIVE_SWAP, '3ef9a7128274910c26147cf405a420f5fb3b35d9')
        self.assertIn('publisher_local/context_worker.py', FILES)
        self.assertIn('publisher_local/context_audio.py', FILES)
        self.assertIn('publisher_local/local_writer.py', FILES)
        self.assertIn('publisher_local/gemini_api.py', FILES)
        self.assertIn('publisher_local/gemini_worker.py', FILES)
        self.assertIn('publisher_local/requirements-timezone.txt', FILES)
        self.assertEqual(PUBLISHER_LOCAL_FREE_RELEASE, 'b631468b3950b58fe03cb143228729f4e803e072')
        self.assertEqual(install_ui.PUBLISHER_LOCAL_FREE_RELEASE, PUBLISHER_LOCAL_FREE_RELEASE)
        self.assertEqual(install_ui.new_manifest()['_base_commit'], 'b631468b3950b58fe03cb143228729f4e803e072')

    def test_context_worker_reload_is_only_requested_when_it_was_already_active(self):
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(install_ui,'CLONE',Path('/tmp/CortaLive-Publisher-Local')), \
             patch.object(install_ui.subprocess,'run') as run:
            home=Path(tmp);stop=home/'context.stop'
            self.assertFalse(install_ui.reload_context_worker(False,home))
            run.assert_not_called()
            stop.touch()  # A pause set during install remains authoritative.
            self.assertFalse(install_ui.reload_context_worker(True,home))
            run.assert_not_called()
            stop.unlink()
            self.assertTrue(install_ui.reload_context_worker(True,home))
            run.assert_called_once_with(['bash','/tmp/CortaLive-Publisher-Local/publisher_local/context_service.sh','reload'],
                                        check=True,timeout=120)

    def test_wait_context_worker_accepts_delayed_startup(self):
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(install_ui,'api',side_effect=[{'context_service':'OFFLINE'},{'context_service':'ACTIVE'}]) as api, \
             patch.object(install_ui.time,'sleep') as sleep:
            self.assertEqual(install_ui.wait_context_worker(context_home=tmp),{'context_service':'ACTIVE'})
            self.assertEqual(api.call_count,2)
            sleep.assert_called_once_with(1)

    def test_wait_context_worker_fails_closed_when_offline(self):
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(install_ui,'api',return_value={'context_service':'OFFLINE'}), \
             patch.object(install_ui.time,'monotonic',side_effect=[0,31]):
            with self.assertRaisesRegex(RuntimeError,'Worker de contexto'):
                install_ui.wait_context_worker(context_home=tmp)

    def test_wait_context_worker_respects_pause(self):
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(install_ui,'api',return_value={'context_service':'PAUSED'}) as api:
            (Path(tmp)/'context.stop').touch()
            self.assertEqual(install_ui.wait_context_worker(context_home=tmp),{'context_service':'PAUSED'})
            api.assert_called_once_with('/api/publisher/status')

    def test_rollback_restores_new_gemini_worker_and_removes_new_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);live=root/'live';backup=root/'backup'
            old=b'previous worker';backup_file=backup/'publisher_local/gemini_worker.py'
            backup_file.parent.mkdir(parents=True);backup_file.write_bytes(old)
            target=live/'publisher_local/gemini_worker.py';target.parent.mkdir(parents=True);target.write_bytes(b'candidate worker')
            extra=live/'publisher_local/gemini_api.py';extra.parent.mkdir(parents=True,exist_ok=True);extra.write_bytes(b'new')
            manifest={name:None for name in FILES}
            manifest['publisher_local/gemini_worker.py']={'sha':hashlib.sha256(old).hexdigest(),'mode':0o600}
            with patch.object(install_ui,'LIVE',live):install_ui.restore(backup,manifest)
            self.assertEqual(target.read_bytes(),old)
            self.assertFalse(extra.exists())


if __name__ == '__main__':
    unittest.main()
