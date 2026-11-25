import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from publisher_local.queue_local import Queue
from publisher_local.metadata import suggest,context_map,repetitive,usable_segment

class MetadataTests(unittest.TestCase):
    def test_transcript_grounded(self):
        s=suggest('Trecho da transmissão','Gabepeixe','Vamos comprar um carro novo no GTA. O dinheiro acabou e precisamos voltar para casa.')
        self.assertEqual(s['context'],'transcript')
        self.assertIn('#GTA',s['caption'])
        self.assertNotIn('#Minecraft',s['caption'])
        self.assertIn(s['excerpt'],s['caption'])
    def test_repeated_phrase_is_rejected(self):
        text='Vamos cheirar, vem Lucia. É muito difícil. '+('Vamos cheirar, '*15)+'Ainda que eu não sei.'
        self.assertTrue(repetitive(text))
        self.assertFalse(usable_segment(text))
        self.assertEqual(suggest('Trecho da transmissão','gabepeixe',text)['context'],'missing')
    def test_salvage_good_sentence_from_repetition(self):
        from publisher_local.metadata import usable_fragments
        text='Vamos comprar um carro novo no GTA. '+('Vamos cheirar, '*20)+'Vamos cheirar.'
        result=usable_fragments(text)
        self.assertEqual(result,'Vamos comprar um carro novo no GTA.')
    def test_distinct_speech_is_accepted(self):
        self.assertTrue(usable_segment('Vamos comprar um carro novo no GTA.'))
        self.assertFalse(repetitive('Vamos comprar um carro novo no GTA.'))
    def test_no_context(self):
        s=suggest('gabepeixe · Trecho da transmissão','gabepeixe','')
        self.assertEqual(s['context'],'missing')
        self.assertNotIn('Trecho da transmissão',s['caption'])
    def test_contextual_title(self):
        s=suggest('A missão terminou no Minecraft','Gabepeixe','')
        self.assertEqual(s['context'],'title')
        self.assertIn('#Minecraft',s['caption'])
    def test_cached_transcript_and_readonly_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);src=root/'source';(src/'clips').mkdir(parents=True)
            q=Queue(root/'queue',src)
            try:
                db=sqlite3.connect(src/'next.sqlite3')
                db.execute('CREATE TABLE clips(id TEXT,filename TEXT,title TEXT,score REAL,duration REAL,created REAL,source_name TEXT,transcript TEXT)')
                (src/'clips'/'a.mp4').write_bytes(b'clip')
                db.execute('INSERT INTO clips VALUES(?,?,?,?,?,?,?,?)',('a','a.mp4','Trecho da transmissão',90,90,time.time()+1,'Gabepeixe',''))
                db.commit();q.scan()
                self.assertEqual(context_map(q,['a'])['a']['context'],'missing')
                h=q.db.execute("SELECT digest FROM clips WHERE id='a'").fetchone()[0]
                q.db.execute('INSERT INTO publication_transcripts VALUES(?,?,?)',('a',h,'Vamos comprar um carro novo no GTA.'))
                q.db.commit()
                self.assertEqual(context_map(q,['a'])['a']['context'],'transcript')
                self.assertEqual(db.execute('SELECT transcript FROM clips').fetchone()[0],'')
                db.close()
            finally:q.db.close()
if __name__=='__main__':unittest.main()
