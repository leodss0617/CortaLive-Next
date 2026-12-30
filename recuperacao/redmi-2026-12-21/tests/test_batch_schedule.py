import json
from unittest.mock import patch
from publisher_local.test_background import BackgroundTests
from publisher_local.background import process
class BatchSchedule(BackgroundTests):
 def set_batch(self,days=8):
  self.add('a')
  row=self.q.db.execute('SELECT payload FROM zernio_submissions WHERE clip_id=?',('a',)).fetchone()
  p=json.loads(row[0]);p.update(approved_live_id='hybrid-vps-'+'a'*32,approval_expires_at=self.now+days*86400)
  self.q.db.execute('UPDATE zernio_submissions SET payload=? WHERE clip_id=?',(json.dumps(p),'a'));self.q.db.commit()
 def test_reviewed_specific_batch_can_send_after_first_day(self):
  self.set_batch()
  self.info['public_only_direct']=True
  with patch('publisher_local.background.creator',return_value=('account',self.info)),patch('publisher_local.background.upload',return_value='https://media.zernio.com/a.mp4') as upload,patch('publisher_local.background.request',return_value={'post':{'_id':'remote'}}):
   process(self.q,'fixture',self.now+2*86400)
   self.assertEqual(self.state(),'SUBMITTED')
   upload.assert_called_once()
 def test_expired_batch_does_not_send(self):
  self.set_batch()
  with patch('publisher_local.background.upload') as upload:
   process(self.q,'fixture',self.now+9*86400)
   self.assertEqual(self.state(),'EXPIRED');upload.assert_not_called()
 def test_overlong_extension_rejected(self):
  self.set_batch(9)
  with patch('publisher_local.background.upload') as upload:
   process(self.q,'fixture',self.now+2*86400)
   self.assertIn(self.state(),('EXPIRED','INVALID'));upload.assert_not_called()
