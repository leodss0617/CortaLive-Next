import unittest,tempfile,sqlite3,time
from pathlib import Path
from publisher_local.queue_local import Queue,digest
from publisher_local.context_worker import init
from publisher_local import vps_transcript
class TestVpsTranscript(unittest.TestCase):
 def test_only_received_exact_media_and_valid_transcript_becomes_ready(self):
  with tempfile.TemporaryDirectory() as td:
   root=Path(td);src=root/'src'; (src/'clips').mkdir(parents=True)
   ids=['a'*32,'b'*32,'c'*32]
   q=Queue(root/'q',src);init(q)
   db=sqlite3.connect(src/'next.sqlite3')
   db.execute('create table clips(id text,filename text,duration real,source_platform text,delivery_origin text)')
   db.execute('create table vps_delivery_receipts(id text,sha256 text,size integer)')
   good=' '.join(['A conversa explicou como o trabalho mudou depois da viagem e os amigos comentaram opções diferentes para organizar as próximas atividades.','Eles discutiram detalhes do planejamento, horários, transporte, custos, ideias, alternativas e expectativas para encontrar uma solução prática.']*4)
   rows=[];man={}
   for i,id in enumerate(ids):
    filename=id+'.mp4'; p=src/'clips'/filename;p.write_bytes(('dummy'+id).encode());sha=digest(p)
    db.execute('insert into clips values(?,?,?,?,?)',(id,filename,90,'kick','vps'));db.execute('insert into vps_delivery_receipts values(?,?,?)',(id,sha,p.stat().st_size))
    q.db.execute('insert into clips(id,filename,digest,score,duration,caption,created,source_platform) values(?,?,?,?,?,?,?,?)',(id,filename,sha,90,90,'test',i,'kick'))
    rows.append(dict(id=id,filename=filename,source_platform='kick',duration=90,transcript=good if i!=2 else 'oi'))
    man[id]={'id':id,'filename':filename,'sha256':sha if i!=1 else 'd'*64,'size':p.stat().st_size,'duration':90,'source_platform':'kick'}
   db.commit();q.db.commit()
   n=vps_transcript.reuse(q,lambda:[*rows],lambda id:man[id],now=100)
   self.assertEqual(n,1)
   self.assertEqual(q.db.execute('select clip_id,state from context_work').fetchall()[0][:],(ids[0],'DONE'))
   self.assertEqual(q.db.execute('select count(*) from publication_transcripts').fetchone()[0],1)
   self.assertEqual(q.db.execute('select count(*) from zernio_submissions').fetchone()[0],0)
   q.db.close();db.close()
