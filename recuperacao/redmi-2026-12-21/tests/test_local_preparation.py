import unittest
from unittest.mock import patch
from publisher_local.test_context_worker import ContextWorkerTests
from publisher_local import context_worker as w
class LocalPreparation(ContextWorkerTests):
    def test_local_mode_never_starts_external_analysis(self):
        (self.q.home/'local-preparation-only').touch()
        with patch.object(self.q,'scan'),patch.object(w,'audio_slot_available',return_value=False),patch('publisher_local.gemini_worker.tick',side_effect=AssertionError('external Gemini')),patch('publisher_local.hybrid_sync_worker.sync_once',side_effect=AssertionError('external sync')):
            self.assertEqual(w.tick(self.q,100),'AGUARDANDO_RENDERIZACAO')
if __name__=='__main__':unittest.main()
