import hashlib, pathlib, sqlite3, subprocess, tempfile, unittest
from core.vps_receive import commit, local_receipt

class TenMinuteReceiver(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory(); cls.root=pathlib.Path(cls.tmp.name)
        (cls.root/'vps-incoming').mkdir(); cls.stage=cls.root/'vps-incoming'/'test.part'
        with sqlite3.connect(cls.root/'next.sqlite3') as d:
            d.executescript('''CREATE TABLE jobs(id TEXT PRIMARY KEY,url TEXT,platform TEXT,state TEXT,message TEXT,created REAL,updated REAL); CREATE TABLE clips(id TEXT PRIMARY KEY,job_id TEXT,filename TEXT,title TEXT,score REAL,duration REAL,created REAL,source_name TEXT,source_platform TEXT,capture_accepted INTEGER,delivery_origin TEXT);''')
        subprocess.run(['ffmpeg','-nostdin','-loglevel','error','-y','-f','lavfi','-i','color=c=black:s=720x1280:r=1','-f','lavfi','-i','anullsrc=r=8000:cl=mono','-t','600','-c:v','libx264','-threads','2','-preset','ultrafast','-c:a','aac','-f','mp4',str(cls.stage)],check=True,timeout=150)
        cls.m=dict(id='a'*32,job_id='b'*32,filename='a'*32+'.mp4',sha256=hashlib.sha256(cls.stage.read_bytes()).hexdigest(),size=cls.stage.stat().st_size,duration=600.,title='teste',source_platform='kick',source_name='teste',score=90.)
    @classmethod
    def tearDownClass(cls): cls.tmp.cleanup()
    def test_regular_native_600_durable(self):
        self.assertEqual(commit(self.root,self.stage,self.m),'new')
        self.assertTrue(local_receipt(self.root,self.m['id']))
        self.assertEqual(hashlib.sha256((self.root/'clips'/self.m['filename']).read_bytes()).hexdigest(),self.m['sha256'])
        self.assertEqual(commit(self.root,self.stage,self.m),'already')
    def test_regular_native_over_cap_rejected(self):
        with self.assertRaisesRegex(ValueError,'invalid manifest'): commit(self.root,self.stage,dict(self.m,duration=601.))
    def test_legacy_duration_not_relaxed(self):
        with self.assertRaisesRegex(ValueError,'invalid manifest'): commit(self.root,self.stage,dict(self.m,source_platform='legacy-hybrid',job_id='hybrid'+'b'*32))

if __name__=='__main__': unittest.main()
