import unittest,tempfile
from pathlib import Path
from types import SimpleNamespace
from core import studio_http
class EditExisting(unittest.TestCase):
 def test_variant_and_valid_native(self):
  with tempfile.TemporaryDirectory() as tmp:
   data=Path(tmp); (data/'clips').mkdir();(data/'edits').mkdir()
   native='a'*32;alt='b'*32
   source=data/'clips'/(native+'.mp4');source.write_bytes(b'native')
   edited=data/'edits'/(alt+'.mp4');edited.write_bytes(b'edit')
   def qry(sql,params,one):
    if 'clip_edits' in sql:return {'title':'Original'} if params==(alt,) else None
    return {'filename':source.name,'title':'Original'} if params==(native,) else None
   e=SimpleNamespace(DATA=data,qry=qry)
   self.assertEqual(studio_http.from_engine(e,native)[0],source)
   self.assertEqual(studio_http.from_engine(e,alt)[0],edited)
   self.assertIsNone(studio_http.from_engine(e,'c'*32))
   edited.unlink();edited.symlink_to(source)
   self.assertIsNone(studio_http.from_engine(e,alt))
 def test_entry(self):
  root=Path(__file__).resolve().parents[1]
  app=(root/'web/app.js').read_text()
  html=(root/'web/index.html').read_text()
  self.assertIn("actionButton('edit','Editar no Studio'",app)
  self.assertIn('id="studioChooseClip"',html)
  self.assertIn("notify('Não foi possível abrir o clipe no Studio:",(root/'web/studio.js').read_text())
if __name__=='__main__':unittest.main()
