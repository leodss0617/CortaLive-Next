import unittest,tempfile,subprocess,json,wave
from pathlib import Path
from core import dynamic_layout as d
class DynamicTests(unittest.TestCase):
    camera=(0.,.1,.36,.32)
    faces=((.06,.17,.08,.15),(.22,.18,.08,.16),(.45,.21,.28,.32))
    def test_five_modes_and_gameplay_priority(self):
        f=self.faces;c=self.camera
        self.assertEqual(set(d.MODES),{'reaction','solo','group','reaction_large','content'})
        for motion in (0,8,20,50):
            self.assertEqual(d.choose_mode(f[:1],c,5,motion,True),'reaction')
            self.assertEqual(d.choose_mode((),c,5,motion,False),'reaction')
        self.assertEqual(d.choose_mode((f[0],f[2]),c,5,40),'reaction') # game face is not guest
        self.assertEqual(d.choose_mode(f[:2],c,5,20),'group')
        self.assertEqual(d.choose_mode(f[2:],(),5,0),'solo')
        self.assertEqual(d.choose_mode((),(),0,0),'content')
        self.assertEqual(d.choose_mode(f[:1],c,25,4,True,True),'reaction_large')
        self.assertEqual(d.choose_mode(f[:1],c,25,4,True,False),'reaction')
    def test_stability(self):
        f=self.faces;c=self.camera
        p=d.stable_plan([(0,'reaction',f[:1],c),(5,'reaction',f[:1],c),(10,'content',(),()),(15,'reaction',f[:1],c),(20,'reaction',f[:1],c),(25,'group',f[:2],c),(30,'group',f[:2],c)],35)
        self.assertEqual([x.mode for x in p],['reaction','group'])
        self.assertEqual(p[0].start,0);self.assertEqual(p[-1].end,35);self.assertEqual(p[0].end,p[1].start)
    def test_aliases_and_safety(self):
        for v in d.PREFERENCES:
            self.assertIn(d.normalize_preference(v),('auto',)+tuple('layout_'+m for m in d.MODES))
        self.assertEqual(d.safe_mode('group',self.faces[:1],self.camera),'reaction')
        self.assertEqual(d.safe_mode('solo',self.faces[:1],self.camera),'solo')
        self.assertEqual(d.safe_mode('reaction',(),()),'content')
    def test_landscape_no_large_empty_fallback(self):
        scene=d.Scene(0,5,'content')
        g=d.graph([scene],1920,1080,brand=False)
        self.assertNotIn('vstack=inputs=2',g)
        self.assertNotIn('split=2',g)
        self.assertIn('scale=720:1184',g)
        self.assertIn('force_original_aspect_ratio=increase',g)
        self.assertNotIn('force_original_aspect_ratio=decrease',g)
        camera=d.Scene(0,5,'reaction',(),self.camera)
        self.assertEqual(d.band_position(camera),778)
        g=d.graph([camera],1920,1080,brand=False)
        self.assertIn('scale=720:406',g)
        self.assertIn('crop=720:778',g)
    def test_person_tracking_uses_portrait_crop(self):
        p=d.Scene(0,6,'solo',focus=((0,.30),(2,.65),(4,.48),(5,.72)))
        g=d.graph([p],1920,1080,brand=False)
        self.assertIn('if(lt(t,2.000)',g)
        self.assertIn('force_original_aspect_ratio=increase',g)
        self.assertNotIn('force_original_aspect_ratio=decrease',g)
        self.assertEqual(d.choose_mode(((.42,.25,.09,.18),),()),'solo')
    def test_static_portrait_and_global_light_not_live_motion(self):
        import numpy as np
        f=np.zeros((5,80,120),dtype=np.uint8)
        f[:,10:40,10:40]=np.arange(30,dtype=np.uint8)[None,None,:]+80
        for i in range(5):
            f[i]=f[i]+i*4
        self.assertEqual(d.local_face_motion(f,2,(10,10,30,30)),0)
        f[3,16:33,16:33]=200
        self.assertGreater(d.local_face_motion(f,2,(10,10,30,30)),.08)
    def test_camera_role_not_largest_face(self):
        solo=[dict(start=0,end=90,mode='solo',camera=[],confidence=.96)]
        self.assertEqual(d.context_camera_policy(solo,90),(True,[]))
        react=[dict(start=0,end=90,mode='reaction',camera=[0,.1,.36,.32],confidence=.95)]
        veto,known=d.context_camera_policy(react,90)
        self.assertFalse(veto)
        self.assertTrue(d.same_camera(known[0],(.01,.11,.35,.31)))
        self.assertFalse(d.same_camera(known[0],(.60,.1,.36,.32)))
    def test_graph_all_modes_with_real_encode(self):
        root=Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as td:
            p=Path(td);plan=[]
            for i,m in enumerate(d.MODES):
                faces=self.faces[:2] if m=='group' else self.faces[2:] if m=='solo' else self.faces[:1]
                plan.append(d.Scene(i,(i+1),m,faces,self.camera if m in ('reaction','group','reaction_large','content') else (),((0,faces[0]),(0.8,faces[0])) if m=='solo' else ()))
            d.make_brand(root/'assets',p,plan,'Gaules','TITLE MUST NOT APPEAR')
            self.assertNotIn('TITLE MUST NOT APPEAR',(p/'dynamic-labels.ass').read_text())
            self.assertIn('GAULES',(p/'dynamic-labels.ass').read_text())
            graph=d.graph(plan,640,360);self.assertNotIn('boxblur',graph)
            args=['ffmpeg','-hide_banner','-loglevel','error','-y','-f','lavfi','-i','testsrc2=size=640x360:rate=24:duration=5','-f','lavfi','-i','sine=frequency=440:duration=5','-filter_complex_threads','2','-filter_complex',graph,'-map','[out]','-map','1:a:0','-c:v','libx264','-preset','ultrafast','-threads','2','-c:a','aac','-t','5','out.mp4']
            r=subprocess.run(args,cwd=p,capture_output=True,text=True,timeout=100)
            self.assertEqual(r.returncode,0,r.stderr[-3000:])
            meta=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-of','json',str(p/'out.mp4')]))
            v=next(x for x in meta['streams'] if x['codec_type']=='video')
            self.assertEqual((v['width'],v['height']),(720,1280))
            self.assertEqual(int(v['nb_frames']),120)
            self.assertTrue(any(x['codec_type']=='audio' for x in meta['streams']))
if __name__=='__main__':unittest.main()
