import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from core.clip_series import history, read_history, title_map, source_position, caption_for_series

def clip(i,start,job='live1',stream='stream1',title='Resgate do cachorro perdido',text='Resgate do cachorro perdido na floresta, encontramos pegadas perto da ponte.',connection='connection_01'):
    return dict(id=str(i),job_id=job,source_stream_id=stream,source_name='Coringa',
                source_platform='kick',source_channel_id='coringa',sequence_connection=connection,
                sequence_start=start,duration=90,created=i,title=title,transcript=text)

class SeriesTests(unittest.TestCase):
    def test_three_open_then_final(self):
        rows=[clip(1,0,text='Resgate do cachorro perdido na floresta, encontramos pegadas perto da ponte.'),
              clip(2,90,text='Resgate do cachorro perdido: seguimos as pegadas pela ponte, procuramos na floresta.'),
              clip(3,180,text='Resgate do cachorro perdido na floresta, encontramos o cachorro perto da ponte.')]
        self.assertEqual([c['series_label'] for c in history(rows)[0]['clips']],['Parte 1','Parte 2','Parte 3'])
        rows[2]['transcript']+=' Acabou a história.'
        s=history(rows[::-1])[0]
        self.assertTrue(s['closed'])
        self.assertEqual([c['series_title'] for c in s['clips']],[
            'Resgate do cachorro perdido — Parte 1','Resgate do cachorro perdido — Parte 2',
            'Resgate do cachorro perdido — Parte 3 (Final)'])
    def test_explicit_evidence_backed_link_adds_gap_neighbor_only_after_acceptance(self):
        first=clip(1,0)
        second=clip(2,140)
        self.assertEqual(history([first,second]),[])
        accepted={'source_id':'1','candidate_id':'2','accepted':True,
                  'provenance':'gemini-video-v1:human-accepted','confidence':0.85,
                  'evidence':'Shared rescue topic and transcript evidence.'}
        self.assertEqual(len(history([first,second],[accepted])),1)
        self.assertEqual(history([first,second],[dict(accepted,evidence='')]),[])
        self.assertEqual(history([first,second],[dict(accepted,provenance='manual')]),[])
        self.assertEqual(history([first,clip(2,140,job='another-live')],[accepted]),[])

    def test_no_false_final_on_negation_or_continued_speech(self):
        for suffix in (' Não acabou a história.', ' Acabou a história? E agora vamos continuar.',
                       ' Quando acabou a história.'):
            rows=[clip(1,0),clip(2,90)]
            rows[1]['transcript']+=suffix
            self.assertFalse(history(rows)[0]['closed'])
    def test_different_topic_close(self):
        self.assertEqual(history([clip(1,0),clip(2,91,title='Receita bolo chocolate',
            text='Misture farinha açúcar chocolate manteiga ovos e asse no forno.')]),[])
    def test_different_live(self):
        self.assertEqual(history([clip(1,0),clip(2,90,job='live2')]),[])
        self.assertEqual(history([clip(1,0),clip(2,90,stream='stream2')]),[])
        self.assertEqual(history([clip(1,0),clip(2,90,connection='connection_02')]),[])
    def test_generic_and_old(self):
        self.assertEqual(history([clip(1,0,title='Destaque da live',text=''),clip(2,90,title='Destaque da live',text='')]),[])
        self.assertEqual(history([clip(1,None),clip(2,90)]),[])
    def test_restart_sqlite(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'db.sqlite3'
            rows=[clip(1,0),clip(2,90),clip(3,180)]
            keys=list(rows[0])
            con=sqlite3.connect(path)
            con.row_factory=sqlite3.Row
            con.execute('CREATE TABLE clips ('+','.join(keys)+')')
            for row in rows[::-1]:con.execute('INSERT INTO clips VALUES ('+','.join('?' for _ in keys)+')',tuple(row[k] for k in keys))
            con.commit()
            first=title_map(read_history(con))
            con.close()
            con=sqlite3.connect(path);con.row_factory=sqlite3.Row
            self.assertEqual(title_map(read_history(con)),first)
            self.assertEqual(len(first),3)
            con.close()
    def test_position_and_caption(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);files=[p/'connection_01'/f'seg_{i}.ts' for i in range(3)]
            (p/'capture-timeline.json').write_text(json.dumps([{'path':str(x),'dur':30} for x in files]))
            self.assertEqual(source_position(p,files[1:],5),(35,'connection_01'))
            self.assertEqual(source_position(p,files[1:],float('nan')),(None,None))
        self.assertEqual(caption_for_series('História — Parte 2','Original\n#Clipes #Lives'),
                         'História — Parte 2\n#Clipes #Lives')
