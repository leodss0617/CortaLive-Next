import sqlite3
import unittest
from types import SimpleNamespace
from publisher_local.refine_audio import init, store, writer_text
class RefineTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:');self.db.row_factory=sqlite3.Row
        self.q=SimpleNamespace(db=self.db)
        self.db.executescript("""CREATE TABLE clips(id,digest,state);
        CREATE TABLE zernio_submissions(clip_id);
        CREATE TABLE publication_transcripts(clip_id,digest,text);
        CREATE TABLE writer_attempts(clip_id,digest);
        INSERT INTO clips VALUES('a','sha','REVIEW');
        INSERT INTO publication_transcripts VALUES('a','sha','old');
        INSERT INTO writer_attempts VALUES('a','sha');""")
        init(self.q)
        self.row=dict(id='a',digest='sha',text='old',duration=90)
        self.new='Estamos explorando uma fazenda perto do aeroporto. Encontramos um caminho novo entre as árvores. Vamos investigar o túnel e procurar outros locais no mapa da região antes de retornar para casa.'
    def tearDown(self):self.db.close()
    def test_keep_original_and_retry(self):
        self.assertEqual(store(self.q,self.row,self.new),'SMALL_CONTEXTO_PRONTO')
        self.assertEqual(writer_text(self.db,'a','sha','old'),self.new)
        self.assertEqual(self.db.execute('SELECT text FROM publication_transcripts').fetchone()[0],'old')
        self.assertIsNone(self.db.execute('SELECT 1 FROM writer_attempts').fetchone())
        self.assertEqual(writer_text(self.db,'a','other','old'),'old')
    def test_approved_untouched(self):
        self.db.execute("INSERT INTO zernio_submissions VALUES('a')")
        self.assertEqual(store(self.q,self.row,self.new),'SMALL_ADIADO')
        self.assertEqual(writer_text(self.db,'a','sha','old'),'old')
    def test_short_not_used(self):
        self.assertEqual(store(self.q,self.row,'oi'),'SMALL_CONTEXTO_INSUFICIENTE')
        self.assertEqual(writer_text(self.db,'a','sha','old'),'old')
