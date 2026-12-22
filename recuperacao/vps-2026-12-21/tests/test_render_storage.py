import errno
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase,mock
from core.heavy_work import WorkUnavailable
from core import render_storage as s


class RenderStorageTests(TestCase):
    def test_space_failure_is_retryable_and_invalid_media_is_not(self):
        for error in (OSError(errno.ENOSPC,'write failed'),
                      RuntimeError('Falha ao exportar em 9:16: No space left on device'),
                      RuntimeError('Reserva mínima de espaço em disco atingida')):
            with self.subTest(error=error),self.assertRaises(WorkUnavailable):
                with s.defer_on_disk_full():raise error
        with self.assertRaisesRegex(RuntimeError,'Invalid data'):
            with s.defer_on_disk_full():raise RuntimeError('Invalid data found')

    def test_preflight_accounts_for_raw_and_preserves_configured_reserve(self):
        with TemporaryDirectory() as root:
            p=Path(root)/'part.ts';p.write_bytes(b'x'*5000)
            need=s.required_free([p],250,1)
            self.assertGreater(need,1024**3+5000)
            with mock.patch.object(s.shutil,'disk_usage',return_value=mock.Mock(free=need-1)):
                with self.assertRaises(WorkUnavailable):s.check_available(root,[p],250,1)
            with mock.patch.object(s.shutil,'disk_usage',return_value=mock.Mock(free=need)):
                s.check_available(root,[p],250,1)

    def test_near_finish_extension_is_once_and_requires_fresh_progress(self):
        a=s.EncodeBudget(100,300)
        self.assertFalse(a.expired(849, .82))
        self.assertFalse(a.expired(850,.85))
        self.assertTrue(a.expired(910,.92))
        b=s.EncodeBudget(100,300)
        self.assertFalse(b.expired(840,.89))
        self.assertTrue(b.expired(850,.89))

    def test_low_progress_never_extends(self):
        self.assertTrue(s.EncodeBudget(100,300).expired(850,.20))
