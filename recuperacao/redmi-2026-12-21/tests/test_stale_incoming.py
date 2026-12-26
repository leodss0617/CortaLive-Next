import unittest,tempfile,sqlite3,os,time
from pathlib import Path
from core import vps_receive as V
I='a'*32;J='b'*32;K='c'*32
class CleanupTest(unittest.TestCase):
 def test_only_old_redundant_partial_is_removed(self):
  with tempfile.TemporaryDirectory() as td:
   root=Path(td);incoming=root/'vps-incoming';incoming.mkdir()
   with sqlite3.connect(root/'next.sqlite3') as c:
    c.execute('create table vps_delivery_receipts(id text primary key,size int)')
    c.execute('create table cortalive_clip_tombstones(clip_id text primary key)')
    c.executemany('insert into vps_delivery_receipts values(?,?)',[(I,100),(K,100)])
    c.executemany('insert into cortalive_clip_tombstones values(?)',[(I,),(K,)])
   old=incoming/(I+'-old.part');unknown=incoming/(J+'-old.part');new=incoming/(K+'-active.part');real=incoming/(I+'.mp4')
   for f in (old,unknown,new,real):f.write_bytes(b'abc')
   when=time.time()-10000
   for f in (old,unknown,real):os.utime(f,(when,when))
   symlink=incoming/(I+'-symlink.part');symlink.symlink_to(real)
   result=getattr(V,'cleanup_received_partials',lambda root:(0,0))(root)
   self.assertEqual(result,(1,3));self.assertFalse(old.exists());self.assertTrue(all(f.exists() for f in (unknown,new,real,symlink)))
if __name__=='__main__':unittest.main()
