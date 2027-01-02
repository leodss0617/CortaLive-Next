import tempfile,unittest,sqlite3,hashlib,time
from pathlib import Path
from core import clip_trash as t
class TestImmediateTrash(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);(self.root/'clips').mkdir()
  c=sqlite3.connect(self.root/'next.sqlite3');c.executescript("CREATE TABLE clips(id TEXT PRIMARY KEY,filename TEXT,title TEXT,duration REAL,score REAL,delivery_origin TEXT); CREATE TABLE vps_delivery_receipts(id TEXT PRIMARY KEY,sha256 TEXT,size INTEGER,received REAL);");c.close()
  self.remote=[]
 def tearDown(self):self.tmp.cleanup()
 def add(self,n,now=100,remote=True,delete=True):
  i=f'{n:032x}';p=self.root/'clips'/(i+'.mp4');p.write_bytes(b'test fixture '+str(n).encode());h=hashlib.sha256(p.read_bytes()).hexdigest();size=p.stat().st_size
  c=sqlite3.connect(self.root/'next.sqlite3');c.execute('INSERT INTO clips VALUES(?,?,?,?,?,?)',(i,p.name,'sample',1,0,'vps' if remote else 'local'));c.execute('INSERT INTO vps_delivery_receipts VALUES(?,?,?,?)',(i,h,size,now));c.commit();c.close()
  t.prepare(self.root,i,now)
  if delete:
   c=sqlite3.connect(self.root/'next.sqlite3');c.execute('DELETE FROM clips WHERE id=?',(i,));c.execute('INSERT INTO cortalive_clip_tombstones VALUES(?,?)',(i,now));c.commit();c.close();p.unlink()
  return i,h,size
 def ack(self,*v):self.remote.append(v)
 def test_sync_before_expiration_and_keep_local(self):
  i,h,s=self.add(1);t.purge(self.root,self.ack,101)
  self.assertEqual(self.remote,[(i,h,s)]);self.assertTrue((self.root/'clip-trash'/(i+'.mp4')).is_file());self.assertEqual(len(t.entries(self.root,101)),1)
  t.purge(self.root,self.ack,102);self.assertEqual(len(self.remote),1)
  t.purge(self.root,self.ack,7301);self.assertFalse((self.root/'clip-trash'/(i+'.mp4')).exists());self.assertEqual(len(self.remote),1)
 def test_failed_remote_retries_and_keeps_local(self):
  i,h,s=self.add(2)
  def fail(*v):self.remote.append(v);raise OSError()
  t.purge(self.root,fail,101);self.assertEqual(len(self.remote),1);self.assertEqual(len(t.entries(self.root,101)),1)
  t.purge(self.root,self.ack,102);self.assertEqual(self.remote,[(i,h,s),(i,h,s)])
 def test_no_action_for_unmarked_or_local(self):
  a=self.add(3,remote=False);b=self.add(4,delete=False);t.purge(self.root,self.ack,101);self.assertEqual(self.remote,[])
 def test_restore_after_remote_keeps_media_and_removes_pending(self):
  i,h,s=self.add(5);t.purge(self.root,self.ack,101)
  t.restore(self.root,i,102);self.assertTrue((self.root/'clips'/(i+'.mp4')).is_file());t.purge(self.root,self.ack,103);self.assertEqual(self.remote,[(i,h,s)])
 def test_no_head_of_line_blocking(self):
  ids=[self.add(i) for i in range(10,17)]
  def fail(*v):self.remote.append(v);raise OSError()
  t.purge(self.root,fail,101);self.assertEqual(len(self.remote),5)
  t.purge(self.root,self.ack,102);self.assertTrue(all(x in self.remote for x in ids))
if __name__=='__main__':unittest.main()
