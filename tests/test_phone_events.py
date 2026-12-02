import json, tempfile, time, unittest, urllib.request, urllib.error, threading
from pathlib import Path
from unittest.mock import patch
from http.server import ThreadingHTTPServer
from core import engine
class PhoneEventsTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
  self.p=patch.object(engine,'DB',Path(self.temp.name)/'next.sqlite3');self.p.start();self.addCleanup(self.p.stop)
 def test_capture_first_real_block_not_connection_or_reconnect(self):
  j=engine.create('https://kick.com/teststream')
  self.assertEqual(engine.phone_events()['events'],[])
  engine.logjob(j['id'],'CONNECTING',segments=0)
  self.assertEqual(engine.phone_events()['events'],[])
  engine.logjob(j['id'],'CAPTURING',segments=1,seconds=10)
  engine.logjob(j['id'],'RECONNECTING',segments=1)
  engine.logjob(j['id'],'CAPTURING',segments=2,seconds=20)
  a=engine.phone_events()
  self.assertEqual(len(a['events']),1)
  self.assertEqual(a['events'][0]['kind'],'live_started')
  self.assertEqual(a['events'][0]['name'],'teststream')
  self.assertEqual(engine.phone_events(a['next_cursor'])['events'],[])
  self.assertEqual(engine.phone_events(since=time.time()+1)['events'],[])
  # New session for same channel is a distinct live event.
  engine.exe("UPDATE jobs SET state='STOPPED',stop=1 WHERE id=?",(j['id'],))
  k=engine.restart_stopped_job(j['id']);engine.logjob(k['id'],'CAPTURING',segments=1)
  self.assertEqual(len(engine.phone_events(a['next_cursor'])['events']),1)
 def test_clip_saved_and_hybrid_not_notified(self):
  j=engine.create('https://kick.com/teststream')
  for i,platform in (('a','kick'),('b','hybrid')):
   engine.exe('INSERT INTO clips(id,job_id,filename,title,score,duration,created,source_platform,source_name) VALUES(?,?,?,?,?,?,?,?,?)',(i*32,j['id'],i+'.mp4','title',90,90,time.time(),platform,'teststream'))
  a=engine.phone_events()['events'];self.assertEqual(len(a),1);self.assertEqual(a[0]['kind'],'clip_ready')
 def test_auth_and_cursor(self):
  server=ThreadingHTTPServer(('127.0.0.1',0),engine.Handler);th=threading.Thread(target=server.serve_forever,daemon=True);th.start()
  self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
  url='http://127.0.0.1:'+str(server.server_port)+'/api/phone-events'
  with self.assertRaises(urllib.error.HTTPError) as e:urllib.request.urlopen(url,timeout=3)
  self.assertEqual(e.exception.code,401)
  req=lambda s:urllib.request.Request(url+s,headers={'Authorization':'Bearer '+engine.KEY})
  self.assertEqual(json.load(urllib.request.urlopen(req('?after=0'),timeout=3)),{'events':[],'next_cursor':0})
  with self.assertRaises(urllib.error.HTTPError) as e:urllib.request.urlopen(req('?after=-1'),timeout=3)
  self.assertEqual(e.exception.code,400)
