import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    from termux_update_guard import api_status_is_idle
except ImportError:
    api_status_is_idle = None


def idle_payload():
    return {
        "jobs": [],
        "clips": [],
        "marks": [],
        "channels": [],
        "engine_online": True,
        "channel_detection": {},
        "total_clips": 0,
        "max_streams": 3,
        "active_captures": 0,
        "render": {
            "current": {
                "kind": None,
                "task_id": None,
                "job_id": None,
                "progress": 0,
                "note": "",
                "cancelable": False,
                "cancel_requested": False,
            },
            "queued": 0,
            "manual_queued": 0,
            "tasks": [],
        },
    }


class ApiStatusIdleGuardTests(unittest.TestCase):
    def idle(self, payload):
        self.assertIsNotNone(api_status_is_idle, "idle guard is not implemented")
        return api_status_is_idle(payload)

    def test_idle_snapshot_with_persistent_current_object_is_idle(self):
        self.assertTrue(self.idle(idle_payload()))

    def test_idle_snapshot_with_valid_resource_mode_remains_compatible(self):
        payload = idle_payload()
        payload['resource_mode'] = {
            'enabled': True, 'safe_optimization': True, 'pressure': 'normal',
            'deferred_reason': None, 'ram_total_kb': 8_000_000,
            'ram_available_kb': 5_000_000, 'swap_total_kb': 8_000_000,
            'swap_free_kb': 5_000_000, 'pswpin_pages': 10, 'pswpout_pages': 20,
            'psi_some_avg10': 0.0, 'psi_full_avg10': 0.0,
            'swap_in_pages_per_sec': 0.0, 'swap_out_pages_per_sec': 0.0,
            'own_processes': {'process_count': 1, 'rss_kb': 100, 'pss_kb': 80, 'swap_kb': 20},
        }
        self.assertTrue(self.idle(payload))
        payload['resource_mode']['pressure'] = 'unexpected'
        self.assertFalse(self.idle(payload))

    def test_installed_previous_resource_mode_schema_is_compatible(self):
        payload = idle_payload()
        payload['resource_mode'] = {
            'enabled': True, 'safe_optimization': True, 'deferred_reason': None,
            'ram_total_kb': 8_000_000, 'ram_available_kb': 5_000_000,
            'swap_total_kb': 8_000_000, 'swap_free_kb': 5_000_000,
            'own_processes': {'process_count': 1, 'rss_kb': 100, 'pss_kb': 80},
        }
        self.assertTrue(self.idle(payload))
        payload['resource_mode']['unknown'] = True
        self.assertFalse(self.idle(payload))

    def test_current_hybrid_status_is_supported_and_pending_work_blocks(self):
        payload=idle_payload()
        payload['hybrid']={'enabled':True,'media_consent':True,'sync':{
            'pending_analysis':0,'pending_deletions':0,'failed':0,
            'counts':{'ANALYZE:DONE':1}}}
        self.assertTrue(self.idle(payload))
        payload['hybrid']['sync']['pending_analysis']=1
        self.assertFalse(self.idle(payload))
        payload['hybrid']['sync']['pending_analysis']=0
        payload['hybrid']['sync']['pending_deletions']=1
        self.assertFalse(self.idle(payload))

    def test_paused_manual_job_is_idle_but_unreported_active_job_blocks(self):
        payload=idle_payload();payload['jobs']=[{'state':'PAUSED'}]
        self.assertTrue(self.idle(payload))
        payload['jobs']=[{'state':'CAPTURING'}]
        self.assertFalse(self.idle(payload))

    def test_active_capture_blocks(self):
        payload = idle_payload()
        payload["active_captures"] = 1
        self.assertFalse(self.idle(payload))

    def test_active_current_render_blocks(self):
        payload = idle_payload()
        payload["render"]["current"].update(kind="manual", task_id="x", job_id="y")
        self.assertFalse(self.idle(payload))

    def test_queued_render_blocks(self):
        payload = idle_payload()
        payload["render"].update(queued=1, manual_queued=1, tasks=[{"kind": "manual"}])
        self.assertFalse(self.idle(payload))

    def test_invalid_or_inconsistent_response_blocks(self):
        self.assertFalse(self.idle(None))
        payload = idle_payload()
        payload["render"]["queued"] = 1
        self.assertFalse(self.idle(payload))

    def test_unknown_schema_blocks(self):
        payload = idle_payload()
        payload["render"]["current"]["new_field"] = None
        self.assertFalse(self.idle(payload))
        payload = idle_payload()
        payload["new_field"] = None
        self.assertFalse(self.idle(payload))


if __name__ == "__main__":
    unittest.main()
