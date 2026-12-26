import unittest,time
from unittest.mock import patch
from core import vps_control as V
J='a'*32
def sample(online=True):
 return {'engine_online':online,'jobs':[{'id':J,'state':'CAPTURING','segments':700}],'channels':[],'render':{'current':{'job_id':J,'kind':'auto','task_id':'b'*32,'progress':80,'note':'Codificando vídeo'},'queued':2,'last_result':{},'monitoring_health':{'jobs':{}}}}
class DiagnosticsTests(unittest.TestCase):
 def test_remote_render_active(self):
  with patch.object(V,'_cached',sample()),patch.object(V,'_stamp',time.monotonic()):
   result=getattr(V,'render_report',lambda:{'engine_online':False,'tasks':[]})()
   self.assertTrue(result['engine_online']);self.assertEqual(result['tasks'][0]['progress'],80);self.assertEqual(result['queued'],2)
 def test_stale_remote_unknown(self):
  with patch.object(V,'_cached',sample()),patch.object(V,'_stamp',time.monotonic()-60):
   result=getattr(V,'render_report',lambda:{'engine_online':False,'tasks':[],'queued':0})()
   self.assertFalse(result['engine_online']);self.assertIsNone(result['queued'])
 def test_system_report_uses_actual_remote_and_separates_legacy(self):
  local={'render':{'active':False,'queued':0},'storage':{'total':1000,'free':600},'hybrid':{'pending_analysis':8,'pending_delete':139,'failed':4}}
  with patch.object(V,'_cached',sample()),patch.object(V,'_stamp',time.monotonic()):
   result=getattr(V,'system_report',lambda x,fetch=None:x)(local,fetch=lambda:{'origin':'vps','disk':{'total_bytes':3000,'free_bytes':1800}})
   self.assertTrue(result['render']['active']);self.assertEqual(result['render']['queued'],2)
   self.assertEqual(result['storage']['free'],1800);self.assertEqual(result['redmi_storage']['free'],600);self.assertTrue(result['hybrid']['legacy'])
if __name__=='__main__':unittest.main()
