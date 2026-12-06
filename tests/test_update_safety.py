import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    from termux_update_guard import api_status_is_idle, hybrid_queue_is_quiescent
except ImportError:
    api_status_is_idle = None
    hybrid_queue_is_quiescent = None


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

    def test_current_hybrid_status_allows_durable_pending_work(self):
        payload=idle_payload()
        payload['hybrid']={'enabled':True,'media_consent':True,'sync':{
            'pending_analysis':0,'pending_deletions':0,'failed':0,
            'counts':{'ANALYZE:DONE':1}}}
        self.assertTrue(self.idle(payload))
        payload['hybrid']['sync']['pending_analysis']=1
        self.assertTrue(self.idle(payload))
        payload['hybrid']['sync']['pending_analysis']=0
        payload['hybrid']['sync']['pending_deletions']=1
        self.assertTrue(self.idle(payload))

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

    def test_recent_sync_telemetry_and_pending_work_do_not_block_safe_update(self):
        payload=idle_payload()
        payload['hybrid']={'enabled':True,'media_consent':True,'sync':{
            'pending_analysis':1,'pending_deletions':2,'failed':3,
            'counts':{'ANALYZE:RETRY':1,'DELETE:FAILED':2},
            'recent':[{'action':'ANALYZE','clip_id':'a'*32,'state':'RETRY','stage':'queued','attempts':1,
                       'failure_attempts':1,'polls':0,'last_error':'REMOTE_UNAVAILABLE','bytes_transferred':0,
                       'prep_ms':0,'upload_ms':0,'gemini_wait_ms':0,'updated':1.0}]}}
        self.assertTrue(self.idle(payload))
        payload['hybrid']['sync']['recent'][0]['unexpected']='field'
        self.assertFalse(self.idle(payload))

    def test_installed_cgroup_and_terminal_hybrid_telemetry_keep_busy_checks(self):
        payload=idle_payload()
        payload['resource_mode']={
            'enabled':True,'safe_optimization':True,'pressure':'normal','deferred_reason':None,
            'ram_total_kb':1000,'ram_available_kb':100,'swap_total_kb':200,'swap_free_kb':100,
            'cgroup_memory_limit_kb':None,'cgroup_memory_available_kb':None,
            'cgroup_swap_limit_kb':None,'cgroup_swap_free_kb':None,
            'pswpin_pages':None,'pswpout_pages':None,'psi_some_avg10':None,'psi_full_avg10':None,
            'swap_in_pages_per_sec':None,'swap_out_pages_per_sec':None,
            'own_processes':{'process_count':1,'rss_kb':100,'pss_kb':80,'swap_kb':20},
        }
        row={'action':'ANALYZE','clip_id':'a'*32,'state':'SENT','stage':'awaiting_clip','attempts':1,
             'failure_attempts':0,'polls':1,'last_error':'','bytes_transferred':0,
             'prep_ms':0,'upload_ms':0,'gemini_wait_ms':0,'updated':1.0}
        payload['hybrid']={'enabled':True,'media_consent':True,'sync':{
            'pending_analysis':1,'pending_deletions':0,'failed':0,'unavailable_analysis':1,
            'counts':{'ANALYZE:SENT':1,'ANALYZE:UNAVAILABLE':1},
            'recent':[row,dict(row,state='UNAVAILABLE',stage='error')]}}
        self.assertTrue(self.idle(payload))
        payload['render']['current']['kind']='auto'
        self.assertFalse(self.idle(payload))
        payload['render']['current']['kind']=None
        payload['resource_mode']['cgroup_swap_limit_kb']='unexpected'
        self.assertFalse(self.idle(payload))
        payload['resource_mode']['cgroup_swap_limit_kb']=None
        payload['hybrid']['sync']['recent'][1]['state']='UNKNOWN'
        self.assertFalse(self.idle(payload))

    def test_supported_installed_280_health_schema(self):
        from scripts.termux_runtime_sync import validate_runtime_health
        payload={'ok':True,'version':'2.8.0','hybrid_protocol':1,'hybrid_config':True,'revision':'release-280'}
        self.assertTrue(validate_runtime_health(payload,expected_revision='release-280'))
        self.assertFalse(validate_runtime_health(payload,expected_revision='other'))

    def test_pending_durable_hybrid_events_survive_maintenance_gate(self):
        import sqlite3,tempfile,time
        from pathlib import Path
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'queue.sqlite3'
            with sqlite3.connect(path) as db:
                db.execute('CREATE TABLE hybrid_events(state TEXT,lease_until REAL)')
                db.executemany('INSERT INTO hybrid_events VALUES(?,?)',[
                    ('PENDING',0),('RETRY',0),('SENT',0),('FAILED',0)])
            self.assertTrue(hybrid_queue_is_quiescent(path,now=100))
            with sqlite3.connect(path) as db:db.execute('INSERT INTO hybrid_events VALUES(?,?)',('IN_FLIGHT',200))
            self.assertFalse(hybrid_queue_is_quiescent(path,now=100))
            self.assertTrue(hybrid_queue_is_quiescent(path,now=201))

    def test_unknown_schema_blocks(self):
        payload = idle_payload()
        payload["render"]["current"]["new_field"] = None
        self.assertFalse(self.idle(payload))
        payload = idle_payload()
        payload["new_field"] = None
        self.assertFalse(self.idle(payload))


if __name__ == "__main__":
    unittest.main()
