import unittest, tempfile, sqlite3, hashlib, importlib.util, types
from pathlib import Path
from unittest.mock import patch
p=Path(__file__).resolve().parents[1]/'publisher_local/vps_delete_client.py'
spec=importlib.util.spec_from_file_location('publisher_local.vps_delete_client_stage',p)
client=importlib.util.module_from_spec(spec);spec.loader.exec_module(client)
class DeferTest(unittest.TestCase):
 def test_vps_delete_is_deferred_and_local_removed(self):
  with tempfile.TemporaryDirectory() as d:
   base=Path(d);(base/'clips').mkdir();cid='a'*32
   data=b'video'*1000;(base/'clips'/(cid+'.mp4')).write_bytes(data)
   with sqlite3.connect(base/'next.sqlite3') as c:
    c.executescript("CREATE TABLE clips(id TEXT,filename TEXT,delivery_origin TEXT);CREATE TABLE vps_delivery_receipts(id TEXT,sha256 TEXT,size INT);CREATE TABLE clip_edits(parent_id TEXT,state TEXT);")
    c.execute('INSERT INTO clips VALUES(?,?,?)',(cid,cid+'.mp4','vps'))
    c.execute('INSERT INTO vps_delivery_receipts VALUES(?,?,?)',(cid,hashlib.sha256(data).hexdigest(),len(data)))
   calls=[]
   def local(ident,propagate):calls.append((ident,propagate));return {'ok':True}
   ui=types.SimpleNamespace(SOURCE=base,HOME=base,delete_local=local)
   with patch.object(client,'confirm_remote',side_effect=AssertionError('remote must wait')):
    result=client.delete_received(ui,cid,defer=True)
   self.assertEqual(calls,[(cid,False)]);self.assertEqual(result['remote_delete_state'],'TRASH')
if __name__=='__main__':unittest.main()
