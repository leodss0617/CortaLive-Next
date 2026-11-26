import unittest
from publisher_local import visual_context as v

HEADER='level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n'
def tsv(lines, confidence=96):
    rows=[]
    for i,(x,y,text) in enumerate(lines,1):
        for j,word in enumerate(text.split(),1):
            rows.append('\t'.join(map(str,[5,1,i,1,1,j,x+(j-1)*50,y,40,16,confidence,word])))
    return HEADER+'\n'.join(rows)

class VisualTests(unittest.TestCase):
    def test_same_column_message(self):
        result=v.extract_evidence(tsv([(880,330,'mas me querem no'),(881,360,'grupo. Preciso')]))
        self.assertEqual(result['title'],'Um convite para o grupo? 👀')
        self.assertIn('me querem no grupo',result['evidence'])
    def test_separate_columns_not_combined(self):
        self.assertIsNone(v.extract_evidence(tsv([(880,330,'mas me querem no'),(100,360,'grupo. Preciso')])))
    def test_low_confidence_not_used(self):
        self.assertIsNone(v.extract_evidence(tsv([(880,330,'mas me querem no grupo')],60)))
    def test_negation_not_reversed(self):
        self.assertIsNone(v.extract_evidence(tsv([(880,330,'não me querem no grupo')])))
    def test_call_context(self):
        self.assertEqual(v.extract_evidence(tsv([(880,330,'esperando a ligação.')]))['tag'],'#Missao')
    def test_local_person_subtitle(self):
        result=v.extract_evidence(tsv([(120,330,'Pessoa local: Epa, que diabo é isso? Quem é você?')]))
        self.assertEqual(result['tag'],'#Encontro')
        self.assertIn('Pessoa local',result['evidence'])
        self.assertIsNone(v.extract_evidence(tsv([(120,330,'Quem é você?')])))
    def test_noise(self):
        self.assertIsNone(v.extract_evidence(tsv([(20,30,'WORK HARD TRAIN HARD'),(880,330,'Nate 45')])))
    def test_standalone_tessdata_uses_explicit_renderer(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            def run(cmd,timeout,check):
                if 'ffmpeg' in cmd:
                    Path(cmd[-1].replace('%02d','01')).touch()
                else:
                    self.assertEqual(cmd[-2:],['-c','tessedit_create_tsv=1'])
                    self.assertNotIn('tsv',cmd)
                    self.assertIn('--tessdata-dir',cmd)
                    Path(cmd[7]).with_suffix('.tsv').write_text(tsv([(880,330,'mas me querem no grupo')]),encoding='utf-8')
            with patch.object(v.shutil,'which',return_value='tesseract'):
                result=v.inspect_video(root/'clip.mp4',root,run,lambda:None,tessdata=root/'model')
            self.assertEqual(result['title'],'Um convite para o grupo? 👀')
    def test_full_scan_considers_later_subtitle(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            calls=[]
            def run(cmd,timeout,check):
                if 'ffmpeg' in cmd:
                    self.assertIn('30',cmd)
                    for i in (1,2):Path(cmd[-1].replace('%02d',f'{i:02d}')).touch()
                else:
                    calls.append(cmd)
                    phrase='esperando a ligação' if len(calls)==1 else 'Pessoa local: Epa, que diabo é isso? Quem é você?'
                    Path(cmd[7]).with_suffix('.tsv').write_text(tsv([(100,50,phrase)]),encoding='utf8')
            with patch.object(v.shutil,'which',return_value='tesseract'):
                result=v.inspect_video(root/'clip.mp4',root,run,lambda:None,full=True)
            self.assertEqual(result['tag'],'#Encontro')
            self.assertEqual(len(calls),2)
    def test_digest_bound_cache(self):
        import tempfile
        from pathlib import Path
        from publisher_local.queue_local import Queue
        with tempfile.TemporaryDirectory() as tmp:
            q=Queue(Path(tmp)/'queue',Path(tmp)/'source')
            try:
                row={'id':'a','digest':'old'}
                v.init_visual(q)
                v.save_visual(q,row,'PENDING',False)
                self.assertEqual(v.visual_row(q,row)['state'],'PENDING')
                self.assertIsNone(v.visual_row(q,dict(row,digest='new')))
                v.save_visual(q,row,'DONE',False,{'title':'Teste','tag':'#Grupo','evidence':'Texto'})
                self.assertEqual(v.visual_row(q,row)['title'],'Teste')
            finally:q.db.close()

if __name__=='__main__':unittest.main()
