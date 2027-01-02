import unittest,sqlite3,json,hashlib,tempfile
from pathlib import Path
from core.timed_speech_repair import repair
class Repair(unittest.TestCase):
    def test_bound_to_original_and_never_approves(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);cid='a'*32;raw='{"duration":10,"files":[]}'
            (p/'clips').mkdir();f=p/'clips'/(cid+'.mp4');f.write_bytes(b'fixture')
            with sqlite3.connect(p/'next.sqlite3') as c:
                c.execute('CREATE TABLE clips (id TEXT, duration REAL, title TEXT, filename TEXT, editorial_state TEXT, editorial_score REAL, editorial_reason TEXT, editorial_reviewed_at REAL)')
                c.execute('CREATE TABLE clip_originals (clip_id TEXT,manifest TEXT)')
                c.execute('INSERT INTO clips VALUES (?,?,?,?,?,?,?,?)',(cid,10,'Frase ruim',f.name,'PENDING',None,'pending',1))
                c.execute('INSERT INTO clip_originals VALUES (?,?)',(cid,raw))
            st=f.stat();proof=dict(clip_id=cid,inode=st.st_ino,size=st.st_size,mtime_ns=st.st_mtime_ns,sha256=hashlib.sha256(f.read_bytes()).hexdigest(),manifest_sha256=hashlib.sha256(raw.encode()).hexdigest(),duration=10,speech=[[0,2,'Começo'],[8,9,'Fim']])
            self.assertFalse(repair(p,dict(proof,manifest_sha256='0'*64)))
            self.assertFalse(repair(p,proof,'Novo título','Outro'))
            self.assertTrue(repair(p,proof,'Novo título','Frase ruim'))
            self.assertFalse(repair(p,proof))
            with sqlite3.connect(p/'next.sqlite3') as c:
                self.assertEqual(c.execute('SELECT title,editorial_state,editorial_score FROM clips').fetchone(),('Novo título','PENDING',None))
                self.assertEqual(json.loads(c.execute('SELECT manifest FROM clip_originals').fetchone()[0])['variant_speech'],proof['speech'])
            self.assertEqual(f.read_bytes(),b'fixture')
if __name__=='__main__':unittest.main()
