import unittest,tempfile
from pathlib import Path
from core import studio_share
from core.studio_store import Studio
class ExportShare(unittest.TestCase):
 def test_current_export_alias_and_stale(self):
  with tempfile.TemporaryDirectory() as t:
   st=Studio(t,reserve=0);p=st.create('Meu corte');out=st.folder(p['id'])/'Studio.mp4';out.write_bytes(b'video1')
   alias=studio_share.record_export(st,p['id'],p['revision'],out)
   self.assertEqual(studio_share.resolve(t,alias),out)
   self.assertEqual(studio_share.export_info(st,p['id'])['share_id'],alias)
   out.write_bytes(b'changed-file')
   self.assertIsNone(studio_share.resolve(t,alias))
if __name__=='__main__':unittest.main()
