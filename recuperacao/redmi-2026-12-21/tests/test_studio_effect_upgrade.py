import unittest, subprocess, tempfile, pathlib
from core.studio_fx import style_fields, filters
class EffectUpgrade(unittest.TestCase):
    def test_looks_accepted(self):
        for key in ('cinema','noir','pastel','detail','camcorder'):
            self.assertEqual(style_fields({'effect':key}),{'effect':key})
    def test_transitions_distinct_and_bounded(self):
        rows=[{'start':0,'end':2},{'start':0,'end':2,'transition':'cinematic'}]
        self.assertIn('d=0.500000',filters(rows,0))
        self.assertIn('d=0.500000',filters(rows,1))
        rows[1]['transition']='flash_soft'
        self.assertIn('d=0.120000',filters(rows,1))
    def test_real_filter_renders(self):
        for key in ('cinema','noir','pastel','detail','camcorder'):
            graph=filters([{'start':0,'end':1,'effect':key}],0).lstrip(',')
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=size=180x320:rate=30:duration=1','-vf',graph,'-f','null','-'],check=True,capture_output=True)
    def test_visual_cards(self):
        js=pathlib.Path('web/studio.js').read_text()
        self.assertIn('studio-look-card',js)
        self.assertIn('aria-pressed',js)
        self.assertIn('flash_soft',js)
if __name__=='__main__': unittest.main()
