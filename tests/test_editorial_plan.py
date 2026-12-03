import json,subprocess,tempfile,unittest
from pathlib import Path
from core import dynamic_layout as d
class EditorialTests(unittest.TestCase):
 def hint(self,start,end,effect,**extra):
  return dict(start=start,end=end,mode='solo',confidence=.98,reason='Ação visível na câmera',camera=[],effect=effect,**extra)
 def test_bounds_and_roles(self):
  s=d.Scene(0,30,'solo',focus=((0,.3),(30,.7)))
  p=d.editorial_plan([s],[self.hint(5,15,'closeup'),self.hint(18,25,'object',detail=[.45,.3,.2,.3])],30)
  self.assertEqual([(x.start,x.end,x.effect) for x in p],[(0,5,'none'),(5,10,'closeup'),(10,18,'none'),(18,25,'object'),(25,30,'none')])
  self.assertAlmostEqual(p[1].focus[0][1],.3+.4/6)
  self.assertEqual(d.editorial_plan([d.Scene(0,30,'content')],[self.hint(5,15,'closeup')],30)[0].effect,'none')
  cam=d.Scene(0,30,'reaction',camera=(0,.1,.3,.3),tracks=((0,(.1,.2,.1,.1)),))
  self.assertEqual(d.editorial_plan([cam],[self.hint(5,15,'closeup')],30)[0].effect,'none')
  h=self.hint(5,15,'object',detail=[.5,.3,.2,.3]);h.update(camera=[0,.1,.3,.3],mode='reaction')
  self.assertEqual(d.editorial_plan([cam],[h],30)[0].effect,'none')
  h=self.hint(5,15,'object',detail=[.95,.3,.2,.3])
  self.assertNotIn('effect',d.validate_context([h],30)[0])
 def test_real_encode_preserves_duration_and_audio(self):
  p=[d.Scene(0,4,'solo',focus=((0,.5),(4,.5)),effect='closeup'),d.Scene(4,8,'solo',focus=((0,.5),),effect='monochrome'),d.Scene(8,12,'solo',focus=((0,.5),),effect='object',detail=(.45,.3,.12,.25))]
  self.assertTrue(d._object_region(p[-1],640,360,720,1184))
  with tempfile.TemporaryDirectory() as td:
   root=Path(td);d.make_brand(Path.cwd()/'assets',root,p,'Canal de teste',None)
   g=d.graph(p,640,360)
   r=subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','testsrc2=s=640x360:r=24:d=12','-f','lavfi','-i','sine=frequency=440:duration=12','-filter_complex_threads','2','-filter_complex',g,'-map','[out]','-map','1:a','-c:v','libx264','-preset','ultrafast','-threads','2','-c:a','aac','out.mp4'],cwd=root,capture_output=True,text=True,timeout=90)
   self.assertEqual(r.returncode,0,r.stderr[-2000:])
   m=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(root/'out.mp4')]))
   v=next(s for s in m['streams'] if s['codec_type']=='video')
   self.assertEqual((v['width'],v['height']),(720,1280));self.assertEqual(int(v['nb_frames']),288)
   self.assertAlmostEqual(float(m['format']['duration']),12,delta=.12)
   self.assertTrue(any(s['codec_type']=='audio' for s in m['streams']))
if __name__=='__main__':unittest.main()
