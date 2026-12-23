import unittest,tempfile,time,json
from pathlib import Path
from core import kick_auto as m,kick_oauth as k
class AutoTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
  self.job='a'*32;self.cid='b'*32;self.now=1798056000
  self.snap={'engine_online':True,'channels':[{'url':'https://kick.com/canal','id':self.cid,'platform':'kick','enabled':1}],
   'jobs':[{'id':self.job,'url':'https://kick.com/canal','platform':'kick','state':'CAPTURING','stop':0}]}
  self.cfg={'account':'Tester','allowed':{'canal':self.cid},'rows':{'canal':{'enabled':True,'next_at':self.now+900}}}
  m.save(self.root,self.cfg);self.sent=[]
 def tearDown(self): self.tmp.cleanup()
 def account(self):return {'name':'Tester','chat_enabled':True}
 def send(self,s,t,n):self.sent.append((s,t,n));return 200,{'sent':True}
 def tick(self,ts,clips=[],snapshot=None,account=None,send=None):
  m.tick(self.root,snapshot or self.snap,clips,account or self.account,send or self.send,lambda:ts)
 def test_interval_and_greeting(self):
  self.tick(self.now);self.tick(self.now+899);self.assertEqual(self.sent,[])
  self.tick(self.now+900);self.assertEqual(len(self.sent),1);self.assertTrue(self.sent[0][1].startswith('🤖 '))
  self.tick(self.now+899+900);self.assertEqual(len(self.sent),1)
  self.tick(self.now+3600);self.assertEqual(len(self.sent),1)
 def test_context_and_exact_job(self):
  self.tick(self.now+900)
  c={'id':'first','job_id':'hybrid-vps-'+self.job,'source_platform':'kick','title':'Boa jogada','created':self.now+1750}
  self.tick(self.now+1800,[dict(c,job_id='other')]);self.assertEqual(len(self.sent),1)
  self.tick(self.now+1800,[c]);self.assertEqual(self.sent[-1][1],m.CONTEXT['game'])
  self.tick(self.now+2700,[dict(c,id='second',created=self.now+2600)]);self.assertEqual(len(self.sent),2)
 def test_stops_when_channel_paused_or_unknown(self):
  for snap in [dict(self.snap,engine_online=False),dict(self.snap,channels=[]),dict(self.snap,jobs=[dict(self.snap['jobs'][0],state='PAUSED')]),
      dict(self.snap,channels=[dict(self.snap['channels'][0],id='c'*32)])]:
   self.tick(self.now+900,snapshot=snap)
  self.assertEqual(self.sent,[])
 def test_failed_send_pauses(self):
  self.tick(self.now+900,send=lambda *a:(502,{}))
  self.assertFalse(m.load(self.root)['rows']['canal']['enabled'])
  self.tick(self.now+1800);self.assertEqual(self.sent,[])
 def test_changed_account_pauses(self):
  self.tick(self.now+900,account=lambda:{'name':'Other','chat_enabled':True})
  self.assertFalse(m.load(self.root)['rows']['canal']['enabled']);self.assertEqual(self.sent,[])
 def test_configure_rejects_unknown(self):
  self.assertEqual(m.configure(self.root,{'channel':'other','enabled':True},self.account())[0],403)
  self.assertEqual(m.configure(self.root,{'channel':'all','enabled':False},{})[0],200)
  self.tick(self.now+900);self.assertEqual(self.sent,[])
 def test_real_chat_contract_mock_transport(self):
  calls=[]
  def req(url,wire,headers):
   calls.append((url,wire))
   if 'channels?' in url:return {'data':[{'slug':'canal','broadcaster_user_id':123,'stream':{'is_live':False}}]}
   raise AssertionError('No sends when offline')
  s=k.Session(clock=lambda:1,request=req)
  s.account=('Tester',100,'dummy-token-for-test',k.CHAT_SCOPES)
  self.assertEqual(s.send_chat('canal',m.GREETINGS[0],automatic=True,expected_account='Tester')[0],409)
  self.assertEqual(len(calls),1)
  self.assertEqual(s.send_chat('canal','no label',automatic=True,expected_account='Tester')[0],400)
  self.assertEqual(s.send_chat('canal',m.GREETINGS[0],automatic=True,expected_account='Other')[0],403)
  self.assertEqual(len(calls),1)
 def test_live_send_payload_label(self):
  calls=[]
  def req(url,wire,headers):
   calls.append((url,wire))
   if 'channels?' in url:return {'data':[{'slug':'canal','broadcaster_user_id':123,'stream':{'is_live':True}}]}
   return {'data':{'is_sent':True}}
  s=k.Session(clock=lambda:1,request=req);s.account=('Tester',100,'dummy-token-for-test',k.CHAT_SCOPES)
  self.assertEqual(s.send_chat('canal',m.GREETINGS[0],automatic=True,expected_account='Tester')[0],200)
  self.assertEqual(json.loads(calls[-1][1]),{'broadcaster_user_id':123,'content':m.GREETINGS[0],'type':'user'})
if __name__=='__main__':unittest.main()
