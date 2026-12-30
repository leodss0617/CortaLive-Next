from unittest.mock import patch
from publisher_local.test_background import BackgroundTests
from publisher_local.background import process
class CadenceTests(BackgroundTests):
 def test_wait_20_minutes_and_preserve_approval(self):
  self.add('first')
  self.add('second')
  with patch('publisher_local.background.creator',return_value=('account',self.info)),patch('publisher_local.background.upload',return_value='https://media.zernio.com/a.mp4'),patch('publisher_local.background.request',return_value={'post':{'_id':'remote'}}) as req:
   process(self.q,'fixture',self.now)
   process(self.q,'fixture',self.now+1199)
   self.assertEqual(req.call_count,1)
   process(self.q,'fixture',self.now+1200)
   self.assertEqual(req.call_count,2)
