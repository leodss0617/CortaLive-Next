from unittest import TestCase
from core import editorial_quality as e

LINES=[(0.,10.,'Vai ser preso se continuar, você precisa fugir.'),
       (32.,40.,'Só rampando para tu fugir.'),
       (120.,130.,'Tá sentindo a pressão, tem policial e resgate.')]
BASE={'confidence':.94,'title':'Fuga sob pressão no Complexo','speech_ids':[1,3],'frame_ids':[2,5],'category':'gameplay'}
class Metadata(TestCase):
 def test_grounded_title_with_canonical_streamer_and_no_fake_outcome(self):
  v=e.metadata_suggestion(BASE,LINES,[1,2,3,4,5],'roonald','Título ruim',complete=False)
  self.assertEqual(v['title'],'Roonald · Fuga sob pressão no Complexo')
  self.assertTrue(v['caption'].endswith('#roonald #Gameplay #Clipes #Lives'))
  self.assertEqual(v['source_title'],'Título ruim')
 def test_incomplete_clip_cannot_claim_a_final_result(self):
  self.assertIsNone(e.metadata_suggestion(dict(BASE,title='Roonald foi preso depois da fuga'),LINES,[1,2,3,4,5],'roonald','Título',complete=False))
 def test_no_grounded_speech_or_multiple_frames_means_abstain(self):
  for candidate in (dict(BASE,speech_ids=[1,1]),dict(BASE,frame_ids=[2,2]),dict(BASE,title='Impressionante prêmio de um milhão'),dict(BASE,confidence=.2),dict(BASE,title='http://example.com'),dict(BASE,category='fake_game')):
   self.assertIsNone(e.metadata_suggestion(candidate,LINES,[1,2,3,4,5],'roonald','Título',complete=False))
 def test_different_source_does_not_inherit_roonald_hashtag(self):
  v=e.metadata_suggestion(BASE,LINES,[1,2,3,4,5],'outro','Título diferente',complete=False)
  self.assertIn('#outro',v['caption']);self.assertNotIn('#roonald',v['caption'])
 def test_bad_metadata_does_not_change_editorial_grade(self):
  grade={'engagement':35,'narrative':30,'framing':70,'complete':False,'confidence':.85,'hook_line':2,'payoff_line':0,'frame_ids':[1,2],'reason':'sem fim','metadata':{'confidence':.1}}
  self.assertEqual(e.assess(grade,LINES,[1,2])['score'],30)

 def test_realistic_model_synonym_requires_two_independent_escape_witnesses(self):
  candidate=dict(BASE,title='Tensão e perseguição em ambiente urbano',speech_ids=[1,2])
  lines=[(0.,4.,'Não tenho para onde correr.'),(40.,44.,'Ele vai chegar logo.'),(90.,94.,'Só rampando para tu fugir!'),(180.,185.,'Vai ser preso!')]
  value=e.metadata_suggestion(candidate,lines,[1,2,3,4,5],'roonald','Título ruim',complete=False)
  self.assertEqual(value['title'],'Roonald · Fuga sob pressão no jogo')
  self.assertEqual(value['speech_ids'],[3,4])
  self.assertIsNone(e.metadata_suggestion(candidate,lines[:3],[1,2,3,4,5],'roonald','Título ruim',complete=False))
  self.assertIsNone(e.metadata_suggestion(dict(candidate,category='conversation'),lines,[1,2,3,4,5],'roonald','Título ruim',complete=False))

 def test_digest_bound_storage_keeps_metadata_independent_from_grade(self):
  import sqlite3,tempfile,hashlib,json
  from pathlib import Path
  from contextlib import closing
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);cid='a'*32;name=cid+'.mp4';(root/'clips').mkdir()
   movie=root/'clips'/name;movie.write_bytes(b'fixture');sha=hashlib.sha256(b'fixture').hexdigest()
   with closing(sqlite3.connect(root/'next.sqlite3')) as c,c:
    c.execute('CREATE TABLE clips (id TEXT PRIMARY KEY,filename TEXT)');c.execute('INSERT INTO clips VALUES (?,?)',(cid,name))
   e.ensure_schema(root)
   metadata=e.metadata_suggestion(BASE,LINES,[1,2,3,4,5],'roonald','Título ruim',complete=False)
   result={'clip_id':cid,'sha256':sha,'version':e.VERSION,'score':30,'evidence_confirmed':False,'complete':False,'metadata':metadata,'speech_lines':3,'samples':5}
   self.assertTrue(e.store_result(root,result))
   with closing(sqlite3.connect(root/'next.sqlite3')) as c:
    score,state,proof=c.execute('SELECT editorial_score,editorial_state,editorial_proof FROM clips').fetchone()
   self.assertEqual((score,state),(30.,'UNCERTAIN'))
   self.assertEqual(json.loads(proof)['metadata'],metadata)
   movie.write_bytes(b'changed');self.assertFalse(e.store_result(root,dict(result,score=95,evidence_confirmed=True)))
