import json,tempfile,subprocess,unittest
from pathlib import Path
from core.studio_store import Studio
from core.studio_export import render
class EffectExport(unittest.TestCase):
 def test_render_new_filters_and_passages(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d); src=root/'source.mp4'
   subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=180x320:r=24:d=2','-f','lavfi','-i','anullsrc=r=48000:cl=stereo','-t','2','-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac',str(src)],check=True)
   st=Studio(root,reserve=0); p=st.create('Synthetic QA',src)
   m=p['media'][0]['id']
   for i,fmt in enumerate(('9:16','16:9','1:1')):
    rows=[{'media':m,'start':0,'end':1,'effect':'cinema'}, {'media':m,'start':1,'end':2,'effect':'noir','transition':('cinematic','flash_soft','mint')[i]}]
    p=st.save(p['id'],p['revision'],rows,[],None,1,output_format=fmt,resolution=720)
    out=root/f'out{i}.mp4';size=((180,320),(320,180),(240,240))[i]
    render(st,p,out,size=size)
    probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration:stream=codec_type,width,height','-of','json',str(out)]))
    v=next(x for x in probe['streams'] if x['codec_type']=='video')
    self.assertEqual((v['width'],v['height']),size)
    self.assertLess(abs(float(probe['format']['duration'])-2),.1)
    self.assertTrue(any(x['codec_type']=='audio' for x in probe['streams']))
    print(fmt,'duration',probe['format']['duration'],'audio present',out.stat().st_size)
if __name__=='__main__':unittest.main()
