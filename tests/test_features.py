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
  with mock.patch('core.render_queue_v28.schedule') as mocked:
   engine.render_pending_marks(jid,complete)
   self.assertTrue(mocked.called)
  m=engine.qry('SELECT * FROM marks WHERE id=?',(mark['id'],),True)
  self.assertEqual(m['status'],'pending')
 def test_vertical_maintains_landscape(self):
  with mock.patch('core.layout_v3.video_size',return_value=(1920,1080)):
   normal=engine.ffmpeg_filter('source.mp4',None,layout_mode='single',focus_tracks=[])
   streamer=engine.ffmpeg_filter('source.mp4',('right',.90,.2),True,layout_mode='reaction')
  # Unconfirmed webcam: one full-height gameplay panel, no duplicate background.
  self.assertIn('scale=720:1280',normal)
  self.assertNotIn('boxblur',normal)
  self.assertNotIn('vstack',normal)
  self.assertIn('vstack=inputs=3',streamer)
  self.assertIn('scale=720:486:force_original_aspect_ratio=increase',streamer)
  self.assertIn('pad=720:640',streamer)
  self.assertNotIn('boxblur',streamer)
  self.assertIn('ass=subtitles.ass',streamer)

if __name__=='__main__':unittest.main()
