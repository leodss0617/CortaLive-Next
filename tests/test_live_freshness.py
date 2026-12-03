import tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from core import render_queue_v28 as q
class FreshTests(unittest.TestCase):
 def test_age_and_no_new_cuts_after_end(self):
  with tempfile.TemporaryDirectory() as td:
   root=Path(td);p=root/'block.ts';p.write_bytes(b'test')
   self.assertTrue(q.fresh_source({'path':p,'received_at':1000},now=1200))
   self.assertFalse(q.fresh_source({'path':p,'received_at':1000},now=1421))
   class E:
    DATA=root
    MIN_AUTO_SCORE=86
    def qry(self,*args,**kwargs):return []
   fresh={'path':str(p),'dur':100,'score':95,'received_at':time.time()}
   stale=dict(fresh,received_at=time.time()-700)
   with patch.object(q,'_engine',E()),patch.object(q,'_enqueue') as enq,patch('core.context_v27.plan_story',return_value=((p,),0,90,0,90,False)) as plan:
    q.schedule('job',[fresh],set(),final=True)
    q.schedule('job',[stale],set(),final=False)
    enq.assert_not_called();plan.assert_not_called()
 def test_no_automatic_historical_rescan_at_boot(self):
  source=(Path(__file__).resolve().parents[1]/'core/engine.py').read_text()
  self.assertNotIn('restore_unpersisted_auto_candidates',source)
if __name__=='__main__':unittest.main()
