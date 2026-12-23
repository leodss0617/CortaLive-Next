import hashlib,sqlite3,tempfile,unittest
from pathlib import Path
from core.clip_trash import prepare,entries,restore,purge,TTL
CID='a'*32
DATA=b'video-sample'*500
class TrashTest(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);(self.root/'clips').mkdir()
  self.media=self.root/'clips'/(CID+'.mp4');self.media.write_bytes(DATA)
  self.db=sqlite3.connect(self.root/'next.sqlite3')
  self.db.executescript("CREATE TABLE clips(id TEXT PRIMARY KEY,filename TEXT,title TEXT,score REAL,duration REAL,delivery_origin TEXT);CREATE TABLE cortalive_clip_tombstones(clip_id TEXT PRIMARY KEY,deleted REAL);CREATE TABLE vps_delivery_receipts(id TEXT PRIMARY KEY,sha256 TEXT,size INTEGER,received REAL);")
  self.sha=hashlib.sha256(DATA).hexdigest()
  self.db.execute('INSERT INTO clips VALUES(?,?,?,?,?,?)',(CID,self.media.name,'Corte',90,5,'vps'))
  self.db.execute('INSERT INTO vps_delivery_receipts VALUES(?,?,?,?)',(CID,self.sha,len(DATA),20));self.db.commit()
 def tearDown(self):self.db.close();self.tmp.cleanup()
 def delete(self):
  self.media.unlink();self.db.execute('DELETE FROM clips WHERE id=?',(CID,));self.db.execute('INSERT INTO cortalive_clip_tombstones VALUES(?,?)',(CID,100));self.db.commit()
 def test_restore_before_expiration(self):
  prepare(self.root,CID,100);self.assertEqual(entries(self.root,101),[]);self.delete()
  self.assertEqual(entries(self.root,101)[0]['remaining_seconds'],7199)
  restore(self.root,CID,7299);self.assertEqual(self.media.read_bytes(),DATA)
  self.assertEqual(self.db.execute('SELECT title,delivery_origin FROM clips').fetchone(),('Corte','vps'))
  self.assertIsNone(self.db.execute('SELECT * FROM cortalive_clip_tombstones').fetchone())
  self.assertEqual(entries(self.root,7299),[])
 def test_expiry_remote_and_no_restore(self):
  prepare(self.root,CID,100);self.delete();calls=[]
  with self.assertRaises(ValueError):restore(self.root,CID,7300)
  purge(self.root,lambda *args:calls.append(args),7300)
  self.assertEqual(calls,[(CID,self.sha,len(DATA))]);self.assertFalse(self.media.exists())
  self.assertEqual(list((self.root/'clip-trash').glob('*.mp4')),[])
 def test_remote_failure_retains_receipt_for_retry(self):
  prepare(self.root,CID,100);self.delete()
  def offline(*args):raise OSError('offline')
  purge(self.root,offline,7300);self.assertEqual(entries(self.root,7300),[])
  self.assertEqual(list((self.root/'clip-trash').glob('*.mp4')),[])
  calls=[];purge(self.root,lambda *args:calls.append(args),7400);self.assertEqual(calls,[(CID,self.sha,len(DATA))])
 def test_failed_delete_never_deletes_remote(self):
  prepare(self.root,CID,100);calls=[];purge(self.root,lambda *args:calls.append(args),7300)
  self.assertEqual(calls,[]);self.assertEqual(self.media.read_bytes(),DATA)
 def test_wrong_receipt_fails_closed(self):
  self.db.execute("UPDATE vps_delivery_receipts SET sha256='bad'");self.db.commit()
  with self.assertRaises(ValueError):prepare(self.root,CID,100)
  self.assertEqual(self.media.read_bytes(),DATA)
 def test_duplicate_delete_prepare_reuses_deadline(self):
  prepare(self.root,CID,100);prepare(self.root,CID,120);self.delete()
  self.assertEqual(entries(self.root,120)[0]['remaining_seconds'],7180)
 def test_unsafe_file_fails_closed(self):
  self.media.unlink();target=self.root/'other.mp4';target.write_bytes(DATA);self.media.symlink_to(target)
  with self.assertRaises(ValueError):prepare(self.root,CID,100)
  self.assertEqual(target.read_bytes(),DATA)
if __name__=='__main__':unittest.main()
