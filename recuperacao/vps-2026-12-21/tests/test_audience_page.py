import tempfile,json,unittest
from pathlib import Path
from core.virtual_audience import evaluate
from core.clip_pages import attach_audience
class PageTest(unittest.TestCase):
 def test_bounded_and_valid(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp); d=root/'virtual-audience';d.mkdir()
   ident='a'*32; r=evaluate(20,[],[]);r.update(clip_id=ident,sha256='b'*64,duration=20,stamp=[1])
   p=d/(ident+'.json');p.write_text(json.dumps(r))
   rows=[{'id':ident,'duration':20,'editorial_score':81},{'id':'../bad','duration':20}]
   attach_audience(rows,root)
   self.assertEqual(rows[0]['editorial_score'],81)
   self.assertNotIn('stamp',rows[0]['virtual_audience'])
   self.assertNotIn('virtual_audience',rows[1])
   p.write_text('broken')
   rows=[{'id':ident,'duration':20}]
   attach_audience(rows,root)
   self.assertNotIn('virtual_audience',rows[0])
