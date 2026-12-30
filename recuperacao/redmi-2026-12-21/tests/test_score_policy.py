from unittest.mock import patch
from test_live_batch import LiveBatchTests
from publisher_local.test_background import BackgroundTests
from publisher_local import ui_api
from publisher_local.background import process
class ScoreQueueTests(LiveBatchTests):
 def lower(self,id,score):
  self.q.db.execute('UPDATE clips SET score=? WHERE id=?',(score,id));self.q.db.commit()
  self.src.execute('UPDATE clips SET score=? WHERE id=?',(score,id));self.src.commit()
 def test_batch_exact_85_rejected_atomically(self):
  self.lower(self.ids[1],85)
  with self.assertRaises(ValueError):ui_api.enqueue_batch(self.body())
  self.assertFalse(self.submissions())
 def test_individual_exact_85_rejected(self):
  self.lower(self.ids[0],85)
  b=self.body();b['caption']='caption #Streamer';b.pop('items');b.pop('live_id')
  with self.assertRaises(ValueError):ui_api.enqueue(self.ids[0],b)
  self.assertFalse(self.submissions())
 def test_source_score_changed_rejected(self):
  self.src.execute('UPDATE clips SET score=84 WHERE id=?',(self.ids[1],));self.src.commit()
  with self.assertRaises(ValueError):ui_api.enqueue_batch(self.body())
  self.assertFalse(self.submissions())
 def test_listing_marks_only_strictly_higher(self):
  self.lower(self.ids[1],85);self.lower(self.ids[2],84.9)
  r={c['id']:c for c in ui_api.listing()['clips']}
  self.assertIs(r[self.ids[0]]['publication_eligible'],True)
  self.assertIs(r[self.ids[1]]['publication_eligible'],False)
  self.assertIs(r[self.ids[2]]['publication_eligible'],False)
class ScoreSenderTests(BackgroundTests):
 def set_score(self,id,score):
  self.q.db.execute('UPDATE clips SET score=? WHERE id=?',(score,id));self.q.db.commit()
  self.db.execute('UPDATE clips SET score=? WHERE id=?',(score,id));self.db.commit()
 def test_highest_first_and_85_never_sends(self):
  self.add('old');self.add('high');self.add('excluded')
  self.set_score('old',86);self.set_score('high',96);self.set_score('excluded',85)
  with patch('publisher_local.background.creator',return_value=('account',self.info)),patch('publisher_local.background.upload',return_value='https://media.zernio.com/a.mp4') as upload,patch('publisher_local.background.request',return_value={'post':{'_id':'remote'}}):
   process(self.q,'fixture',self.now)
   self.assertEqual(self.state('high'),'SUBMITTED')
   self.assertEqual(self.state('old'),'QUEUED')
   self.assertEqual(self.state('excluded'),'INVALID')
   upload.assert_called_once()
 def test_source_below_threshold_never_sends(self):
  self.add('a'); self.db.execute('UPDATE clips SET score=84 WHERE id=?',('a',));self.db.commit()
  with patch('publisher_local.background.creator',return_value=('account',self.info)),patch('publisher_local.background.request',return_value={'post':{'_id':'fixture'}}),patch('publisher_local.background.upload') as up:
   process(self.q,'fixture',self.now);self.assertEqual(self.state(),'INVALID');up.assert_not_called()
