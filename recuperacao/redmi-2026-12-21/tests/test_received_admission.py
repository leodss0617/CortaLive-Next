import unittest
from publisher_local.test_queue import TestLocalQueue
from publisher_local.queue_local import digest
class ReceivedAdmissionTests(TestLocalQueue):
 def test_received_native_clip_is_prepared_despite_legacy_score_threshold(self):
  self.add('received',score=81,duration=480,data=b'exact received media')
  self.add('unverified',score=81,duration=480,data=b'bad receipt')
  self.add('notvps',score=81,duration=480,data=b'not receiver')
  self.db.execute("ALTER TABLE clips ADD COLUMN source_platform TEXT DEFAULT 'kick'")
  self.db.execute("ALTER TABLE clips ADD COLUMN delivery_origin TEXT DEFAULT ''")
  self.db.execute("CREATE TABLE vps_delivery_receipts(id TEXT,sha256 TEXT,size INTEGER)")
  for id in ('received','unverified'):
   p=self.source/'clips'/(id+'.mp4');self.db.execute("UPDATE clips SET delivery_origin='vps' WHERE id=?",(id,))
   self.db.execute("INSERT INTO vps_delivery_receipts VALUES(?,?,?)",(id,digest(p) if id=='received' else 'a'*64,p.stat().st_size))
  self.db.commit();self.q.scan()
  self.assertEqual([(r['id'],r['state']) for r in self.q.rows()],[('received','REVIEW')])
