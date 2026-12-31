from unittest import TestCase
import json
from publisher_local import editorial_policy as e,ui_api
SHA='a'*64
TITLE='Roonald · Fuga sob pressão no jogo'
CAPTION=TITLE+'\n#roonald #Gameplay #Clipes #Lives'
PROOF={'speech_lines':62,'samples':10,'metadata':{'version':'editorial-metadata-v1','title':TITLE,'caption':CAPTION,
 'source_title':'Título automático ruim','confidence':.9,'speech_ids':[2,21],'frame_ids':[1,10],'category':'gameplay'}}
def quality(**changes):
 x={'editorial_version':e.VERSION,'editorial_digest':SHA,'editorial_state':'UNCERTAIN','editorial_score':30,
    'editorial_proof':json.dumps(PROOF,ensure_ascii=False)}
 x.update(changes);return x
class MetadataDisplay(TestCase):
 def test_valid_proof_is_used_as_safe_preview_without_changing_eligibility(self):
  row={'review_digest':SHA,'source_name':'roonald','publication_eligible':False,'editorial_state':'UNCERTAIN','publication_score':30,'audio_ready':True,'state':'REVIEW','analysis_state':'MANUAL','caption':'','context':'transcript_only'}
  ui_api.apply_editorial_preview(row,quality(),'Título automático ruim')
  self.assertEqual(row['caption'],CAPTION);self.assertEqual(row['context'],'editorial_metadata')
  self.assertTrue(row['caption_preview_only'])
  self.assertFalse(row['publication_eligible']);self.assertEqual(row['publication_score'],30);self.assertEqual(row['state'],'REVIEW')
 def test_manual_rename_and_digest_mismatch_prevent_override(self):
  for digest,source_title in [('b'*64,'Título automático ruim'),(SHA,'Título manual novo')]:
   self.assertIsNone(e.reviewed_metadata(quality(),digest,'roonald',source_title))
 def test_reject_invalid_tags_or_missing_evidence(self):
  for key,val in [('caption',TITLE+'\n#Outro #Gameplay #Clipes #Lives'),('speech_ids',[1,1]),('frame_ids',[1,99]),('confidence',.5)]:
   proof=json.loads(json.dumps(PROOF));proof['metadata'][key]=val
   self.assertIsNone(e.reviewed_metadata(quality(editorial_proof=json.dumps(proof)),SHA,'roonald','Título automático ruim'))
 def test_prior_published_submission_not_mutated(self):
  row={'review_digest':SHA,'source_name':'roonald','state':'PUBLISHED','caption':'Original','publication_eligible':False}
  ui_api.apply_editorial_preview(row,quality(),'Título automático ruim')
  self.assertEqual(row['caption'],'Original')
 def test_synced_metadata_becomes_library_suggestion_without_renaming_raw_title(self):
  import tempfile,sqlite3,time
  from pathlib import Path
  from types import SimpleNamespace
  from contextlib import closing
  from core import clip_library
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);(root/'editorial-score-required.enabled').touch();(root/'clips').mkdir()
   cid='b'*32;name=cid+'.mp4';(root/'clips'/name).write_bytes(b'bytes')
   with closing(sqlite3.connect(root/'next.sqlite3')) as db,db:
    db.executescript("CREATE TABLE clips(id TEXT,filename TEXT,title TEXT,delivery_origin TEXT,source_name TEXT);CREATE TABLE vps_delivery_receipts(id TEXT,sha256 TEXT,size INTEGER);CREATE TABLE clip_edits(parent_id TEXT,id TEXT,state TEXT)")
    db.execute("INSERT INTO clips VALUES(?,?,?,?,?)",(cid,name,'Título automático ruim','vps','roonald'))
    db.execute("INSERT INTO vps_delivery_receipts VALUES(?,?,?)",(cid,SHA,5))
   q=SimpleNamespace(source=root)
   data=dict(quality(),id=cid,filename=name,editorial_reviewed_at=time.time())
   self.assertEqual(e.sync(q,[data]),1)
   def qry(sql,args=()):
    with closing(sqlite3.connect(root/'next.sqlite3')) as db:
     db.row_factory=sqlite3.Row;return [dict(x) for x in db.execute(sql,args)]
   rows=qry('SELECT * FROM clips')
   clip_library.add_filter_metadata(rows,qry,root,root/'missing-publisher.sqlite3')
   self.assertEqual(rows[0]['suggested_title'],TITLE);self.assertEqual(rows[0]['title'],'Título automático ruim')
   self.assertEqual(rows[0]['editorial_score'],30);self.assertEqual(rows[0]['editorial_state'],'UNCERTAIN')
   rows[0]['title']='Título manual';rows[0].pop('suggested_title',None)
   clip_library.add_filter_metadata(rows,qry,root,root/'missing-publisher.sqlite3')
   self.assertNotIn('suggested_title',rows[0])
