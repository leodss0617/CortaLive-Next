import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import engine
from core.resource_mode import ResourceMode


class ResourceModeApiTests(unittest.TestCase):
    def test_setting_endpoint_requires_auth_and_updates_only_own_state(self):
        class Handler(engine.Handler):
            def __init__(self, authenticated, body):
                self.path='/api/resource-mode'; self.authenticated=authenticated; self.payload=body
            def body(self): return self.payload
            def auth(self): return self.authenticated
            def out(self, status, payload): return status, payload
        with tempfile.TemporaryDirectory() as temp:
            mode=ResourceMode(Path(temp)/'resource-mode.json', memory_reader=lambda: {
                'ram_total_kb':8_000_000,'ram_available_kb':5_000_000,
                'swap_total_kb':8_000_000,'swap_free_kb':5_000_000})
            with patch.object(engine,'RESOURCE_MODE',mode):
                denied=Handler(False,{'enabled':True}).do_POST()
                allowed=Handler(True,{'enabled':True,'safe_optimization':True}).do_POST()
        self.assertEqual(denied[0],401)
        self.assertEqual(allowed[0],200)
        self.assertTrue(allowed[1]['resource_mode']['enabled'])
        self.assertTrue(allowed[1]['resource_mode']['safe_optimization'])

    def test_render_and_transcription_share_one_reentrant_lock(self):
        self.assertIs(engine.RENDER_LOCK,engine.TRANSCRIBE_LOCK)
        self.assertIs(engine.RENDER_LOCK,engine.HEAVY_WORK_LOCK)


if __name__=='__main__': unittest.main()
