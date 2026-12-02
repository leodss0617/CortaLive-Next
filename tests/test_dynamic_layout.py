import unittest,tempfile,subprocess,json
from pathlib import Path
from core import dynamic_layout as d
class DynamicTests(unittest.TestCase):
    camera=(0.,.1,.30,.30)
    faces=((.08,.17,.10,.15),(.40,.18,.14,.20),(.75,.21,.13,.20),(.58,.52,.13,.20))
    def test_all_modes_are_reachable(self):
        f=self.faces;c=self.camera
        rows=[(f[:1],c,8,9,False,'reaction'),(f[1:2],(),0,0,False,'solo'),(f[:1],c,5,18,False,'gameplay'),(f[:2],(),0,0,False,'duo'),((),(),0,0,False,'content'),(f[:1],c,3,3,False,'side'),(f[:1],c,25,8,False,'reaction_large'),(f[:2],c,5,20,False,'duo_reaction'),(f[:1],c,3,40,False,'gameplay_dominant'),(f[:1],c,3,2,True,'alert'),(f[:3],(),0,0,False,'group')]
        self.assertEqual(set(x[-1] for x in rows),set(d.MODES))
        for faces,cam,i,o,s,m in rows:self.assertEqual(d.choose_mode(faces,cam,i,o,s),m)
    def test_switches_and_ignores_single_outlier(self):
        f=self.faces;c=self.camera
        s=[(0,'reaction',f[:1],c),(5,'reaction',f[:1],c),(10,'group',f[:3],()),(15,'reaction',f[:1],c),(20,'content',(),()),(25,'content',(),()),(30,'group',f[:3],()),(35,'group',f[:3],())]
        p=d.stable_plan(s,40)
        self.assertEqual([x.mode for x in p],['reaction','content','group'])
        self.assertEqual(p[0].start,0);self.assertEqual(p[-1].end,40)
        self.assertTrue(all(x.end==y.start for x,y in zip(p,p[1:])))
    def test_safe_missing_people(self):
        self.assertEqual(d.safe_mode('group',(),()),'content')
        self.assertEqual(d.safe_mode('duo',self.faces[:1],()),'solo')
        self.assertEqual(d.safe_mode('reaction',(),()),'content')
    def test_graph_all_modes_with_real_encode(self):
        root=Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)
            plan=[]
            for i,m in enumerate(d.MODES):
                faces=self.faces[:3] if m=='group' else self.faces[:2] if m.startswith('duo') else self.faces[:1]
                plan.append(d.Scene(i*.5,(i+1)*.5,m,faces,self.camera if m in ('reaction','reaction_large','duo_reaction','gameplay','gameplay_dominant','side','alert') else ()))
            d.make_brand(root/'assets',p,plan,'Gaules','Uma jogada inesperada')
            graph=d.graph(plan,640,360)
            args=['ffmpeg','-hide_banner','-loglevel','error','-y','-f','lavfi','-i','testsrc2=size=640x360:rate=24:duration=5.5','-f','lavfi','-i','sine=frequency=440:duration=5.5','-filter_complex_threads','2','-filter_complex',graph,'-map','[out]','-map','1:a:0','-c:v','libx264','-preset','ultrafast','-threads','2','-c:a','aac','-t','5.5','out.mp4']
            r=subprocess.run(args,cwd=p,capture_output=True,text=True,timeout=100)
            self.assertEqual(r.returncode,0,r.stderr[-3000:])
            meta=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-of','json',str(p/'out.mp4')]))
            v=next(x for x in meta['streams'] if x['codec_type']=='video')
            self.assertEqual((v['width'],v['height']),(720,1280))
            self.assertEqual(int(v['nb_frames']),132)
            self.assertTrue(any(x['codec_type']=='audio' for x in meta['streams']))
if __name__=='__main__':unittest.main()
