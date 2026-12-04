import base64,hashlib,io,json,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from core import remote_render as r,render_queue_v28 as q
class RemoteRenderTests(unittest.TestCase):
 def setUp(self):
  self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup)
  self.root=Path(self.t.name);self.e=SimpleNamespace(DATA=self.root,KEY='test-token-not-real')
  self.cid='a'*32;self.body=b'original-source-bytes'
  self.meta=dict(id=self.cid,sha256=hashlib.sha256(self.body).hexdigest(),duration=90,offset=5,score=95,platform='kick',source_name='Demo',camera='auto',context=[])
 def handler(self,authorized=True,body=None):
  meta=base64.urlsafe_b64encode(json.dumps(self.meta).encode()).decode()
  payload=self.body if body is None else body
  h=SimpleNamespace(headers={'Authorization':'Bearer '+(self.e.KEY if authorized else 'wrong'),'X-CortaLive-Hybrid-Protocol':'1','X-CortaLive-Media-Consent':'yes','Content-Length':str(len(payload)),'X-CortaLive-Render-Metadata':meta},rfile=io.BytesIO(payload),connection=SimpleNamespace(settimeout=lambda t:None))
  h.out=lambda code,result:(code,result)
  return h
 def test_five_minute_original_size_limit(self):
  self.assertGreaterEqual(r.MAX_SOURCE,302*1024*1024)
  self.assertEqual(r.MAX_SOURCE,600*1024*1024)
 def test_reserve_accounts_for_original_and_intermediate(self):
  with patch.dict(r.os.environ,{'CORTALIVE_MIN_FREE_GB':'2'}):
   with patch.object(r.shutil,'disk_usage',return_value=SimpleNamespace(free=5*1024**3)):
    self.assertTrue(r.disk_ready(self.root))
   with patch.object(r.shutil,'disk_usage',return_value=SimpleNamespace(free=3*1024**3)):
    self.assertFalse(r.disk_ready(self.root))
 def test_receipt_requires_hash_and_releases_only_confirmed_result(self):
  (self.root/'remote-render.enabled').touch()
  p=r.folder(self.e,self.cid);p.mkdir();media=p/'result.mp4';media.write_bytes(self.body)
  sha=hashlib.sha256(self.body).hexdigest()
  r.write_json(p/'status.json',{'state':'DONE','sha256':sha})
  h=self.handler();h.headers['X-CortaLive-Result-SHA256']='b'*64
  route='/api/hybrid/render/'+self.cid+'/ack'
  self.assertEqual(r.handle_post(h,self.e,route)[0],409);self.assertTrue(media.exists())
  h.headers['X-CortaLive-Result-SHA256']=sha
  self.assertEqual(r.handle_post(h,self.e,route)[0],200);self.assertFalse(media.exists())
  self.assertEqual(r.handle_post(h,self.e,route)[0],200)
 def test_unreceived_result_is_not_expired(self):
  import os,time
  p=r.folder(self.e,self.cid);p.mkdir();r.write_json(p/'status.json',{'state':'DONE'})
  os.utime(p,(time.time()-r.TTL-5,)*2);r.cleanup(self.e);self.assertTrue(p.exists())
 def test_metadata(self):
  self.assertEqual(r.validated(self.meta)['duration'],90)
  for key,value in [('duration',301),('offset',-1),('id','../escape'),('sha256','invalid'),('platform','local')]:
   with self.assertRaises(ValueError):r.validated(dict(self.meta,**{key:value}))
 def test_auth_and_enable_gate(self):
  self.assertEqual(r.handle_post(self.handler(),self.e,'/api/hybrid/render/'+self.cid)[0],403)
  (self.root/'remote-render.enabled').touch()
  self.assertEqual(r.handle_post(self.handler(False),self.e,'/api/hybrid/render/'+self.cid)[0],403)
 def test_authenticated_upload_integrity(self):
  (self.root/'remote-render.enabled').touch()
  usage=SimpleNamespace(free=10*1024**3)
  with patch('core.heavy_work.available_ram_kb',return_value=1000000),patch.object(r.shutil,'disk_usage',return_value=usage),patch.object(q,'snapshot',return_value={'current':{'kind':None}}),patch.object(r.threading,'Thread') as thread:
   self.assertEqual(r.handle_post(self.handler(body=b'wrong'),self.e,'/api/hybrid/render/'+self.cid)[0],400)
   self.assertFalse(r._slot.locked())
   code,result=r.handle_post(self.handler(),self.e,'/api/hybrid/render/'+self.cid)
   try:
    self.assertEqual(code,202);self.assertEqual(result['state'],'RENDERING')
    self.assertEqual((self.root/'remote-renders'/self.cid/'source.mkv').read_bytes(),self.body)
    thread.assert_called_once()
    self.assertEqual(r.handle_post(self.handler(),self.e,'/api/hybrid/render/'+self.cid)[0],503)
   finally:
    if r._slot.locked():r._slot.release()
 def test_only_a_second_distinct_live_is_dispatched(self):
  first=('auto','live-a','b'*32,(),0,90,95);second=('auto','live-b','c'*32,(),0,90,95)
  manual=('manual','live-c','d'*32,(),0,90,99)
  with patch.object(q,'_current',{'kind':'auto','job_id':'live-a'}),patch.object(q,'_heap',[(10,1,first),(10,2,second)]),patch.object(q,'_remote_current',{}),patch.object(q,'_remote_attempted',set()),patch.object(q,'_read_auto_backlog',return_value=[{'id':second[2]}]):
   self.assertEqual(q._remote_index(self.e),1)
   q._remote_current['job_id']='live-b';self.assertIsNone(q._remote_index(self.e));q._remote_current.clear()
   q._heap.append((0,0,manual));self.assertIsNone(q._remote_index(self.e))
 def test_no_duplicate_ack_if_identity_differs(self):
  (self.root/'remote-render.enabled').touch()
  p=r.folder(self.e,self.cid);p.mkdir()
  r.write_json(p/'meta.json',self.meta);r.write_json(p/'status.json',{'state':'DONE'})
  self.assertEqual(r.handle_post(self.handler(),self.e,'/api/hybrid/render/'+self.cid)[0],200)
  self.meta['duration']=100
  self.assertEqual(r.handle_post(self.handler(),self.e,'/api/hybrid/render/'+self.cid)[0],409)
if __name__=='__main__':unittest.main()
