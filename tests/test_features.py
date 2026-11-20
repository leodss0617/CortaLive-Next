import os,sys,tempfile,unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from core import engine
class Features(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory()
  self.old=(engine.DATA,engine.DB)
  engine.DATA=Path(self.tmp.name)
  engine.DB=engine.DATA/'test.db'
 def tearDown(self):
  engine.DATA,engine.DB=self.old
  self.tmp.cleanup()
 def test_up_to_3_lives_and_manual_mark(self):
  jobs=[engine.create('https://kick.com/channel'+str(i)) for i in range(3)]
  with self.assertRaisesRegex(ValueError,'3 lives'):
   engine.create('https://twitch.tv/fourth')
  jid=jobs[0]['id']
  with self.assertRaisesRegex(ValueError,'primeiro bloco'):
   engine.mark_moment(jid)
  engine.logjob(jid,'CAPTURING','gravando',2,32)
  mark=engine.mark_moment(jid,'Corte aqui!')
  self.assertEqual(mark['status'],'pending')
  self.assertGreaterEqual(mark['offset'],32)
  self.assertEqual(len(engine.qry('SELECT * FROM marks WHERE job_id=?',(jid,))),1)
  with self.assertRaisesRegex(ValueError,'Pare a live'):
   engine.delete_job(jid)
  engine.logjob(jid,'DONE','Concluído')
  res=engine.delete_job(jid)
  self.assertTrue(res['clips_preserved'])
  self.assertIsNone(engine.qry('SELECT * FROM jobs WHERE id=?',(jid,),True))
 def test_mark_gets_context_and_is_completed(self):
  jid=engine.create('https://www.youtube.com/live/abcdefghi')['id']
  engine.logjob(jid,'CAPTURING','gravando',4,70)
  mark=engine.mark_moment(jid)
  complete=[{'dur':20,'path':str(Path(self.tmp.name)/f'{i}.ts')} for i in range(6)]
  for item in complete:Path(item['path']).write_bytes(b'fake segment')
  with mock.patch.object(engine,'render_clip',return_value='fakeid') as mocked:
   engine.render_pending_marks(jid,complete)
   self.assertTrue(mocked.called)
   self.assertTrue(mocked.call_args.kwargs['manual'])
  m=engine.qry('SELECT * FROM marks WHERE id=?',(mark['id'],),True)
  self.assertEqual(m['status'],'done')
  self.assertEqual(m['clip_id'],'fakeid')
 def test_vertical_maintains_landscape(self):
  with mock.patch('core.layout_v3.video_size',return_value=(1920,1080)):
   normal=engine.ffmpeg_filter('source.mp4',None)
   streamer=engine.ffmpeg_filter('source.mp4',('right',.90,.2),True)
  # Unconfirmed webcam: one full-height gameplay panel, no duplicate background.
  self.assertIn('crop=720:1280',normal)
  self.assertNotIn('boxblur',normal)
  self.assertNotIn('vstack',normal)
  self.assertIn('vstack=inputs=2',streamer)
  self.assertIn('ass=subtitles.ass',streamer)

if __name__=='__main__':unittest.main()
