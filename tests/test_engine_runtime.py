import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path


ROOT=Path(__file__).resolve().parent.parent


class EngineRuntimeTests(unittest.TestCase):
    def test_python_m_recovers_manual_and_automatic_renders_from_isolated_data(self):
        with tempfile.TemporaryDirectory(prefix='cortalive-runtime-') as temp:
            data=Path(temp)
            job='a'*32
            mark_id='b'*32
            session=data/'sessions'/job/'connection_01'
            session.mkdir(parents=True)
            source=session/'seg_000001.mp4'
            subprocess.run([
                'ffmpeg','-hide_banner','-loglevel','error','-nostdin','-y',
                '-f','lavfi','-i','color=c=blue:s=180x320:r=8',
                '-f','lavfi','-i','sine=frequency=440:sample_rate=16000',
                '-t','8','-c:v','libx264','-preset','ultrafast','-pix_fmt','yuv420p',
                '-c:a','aac','-shortest',str(source)],check=True,timeout=30)
            (data/'sessions'/job/'capture-timeline.json').write_text(json.dumps([
                {'path':str(source),'dur':100,'score':90,'connection':'connection_01'}
            ]),encoding='utf-8')
            env=dict(os.environ,CORTALIVE_DATA=str(data),CORTALIVE_RENDER_WIDTH='180',
                     CORTALIVE_TRANSCRIBE='1',PYTHONDONTWRITEBYTECODE='1')
            seed=subprocess.run([
                sys.executable,'-c',
                "from core import engine; engine.db(); "
                f"engine.exe('INSERT INTO jobs(id,url,platform,state,message,created,updated,segments,seconds,stop) VALUES(?,?,?,?,?,?,?,?,?,?)',('{job}','local://fixture','local','DONE','test',1,1,1,100,0)); "
                f"engine.exe('INSERT INTO marks(id,job_id,offset,created,status,clip_id,note) VALUES(?,?,?,?,?,?,?)',('{mark_id}', '{job}',50,1,'pending','','manual test')); "
                f"engine.exe('INSERT INTO layouts(job_id,camera) VALUES(?,?)',('{job}','single'))",
            ],cwd=ROOT,env=env,capture_output=True,text=True,timeout=30)
            self.assertEqual(seed.returncode,0,seed.stderr)
            with socket.socket() as sock:
                sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
            proc=subprocess.Popen([sys.executable,'-m','core.engine','--host','127.0.0.1','--port',str(port)],
                                  cwd=ROOT,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            try:
                deadline=time.monotonic()+100
                healthy=False
                while time.monotonic()<deadline and proc.poll() is None:
                    try:
                        with urllib.request.urlopen(f'http://127.0.0.1:{port}/health',timeout=1) as response:
                            healthy=response.status==200
                            break
                    except Exception:
                        time.sleep(.1)
                self.assertTrue(healthy,'python -m core.engine did not become healthy')
                token=(data/'token.txt').read_text(encoding='utf-8').strip()
                deadline=time.monotonic()+90
                saw_visible_phase=False
                while time.monotonic()<deadline:
                    request=urllib.request.Request(f'http://127.0.0.1:{port}/api/status',
                                                   headers={'Authorization':'Bearer '+token})
                    with urllib.request.urlopen(request,timeout=2) as response:
                        status=json.loads(response.read())
                    current=status['render']['current']
                    if current.get('kind') and (current.get('progress',0)>0 or current.get('note')):
                        saw_visible_phase=True
                    with sqlite3.connect(data/'next.sqlite3') as conn:
                        mark=conn.execute('SELECT status FROM marks WHERE id=?',(mark_id,)).fetchone()
                        clips=conn.execute('SELECT title,filename FROM clips WHERE job_id=? ORDER BY created',(job,)).fetchall()
                    if mark and mark[0]=='done' and len(clips)>=2:break
                    time.sleep(.2)
                self.assertEqual(mark[0] if mark else None,'done')
                self.assertEqual(len(clips),2)
                self.assertTrue(saw_visible_phase,'render phase was not visible through /api/status')
                self.assertEqual(clips[0][0],'Momento marcado por você')
                for _,filename in clips:
                    output=data/'clips'/filename
                    self.assertTrue(output.is_file())
                    probe=subprocess.run(['ffprobe','-v','error','-show_entries','stream=codec_type',
                                          '-of','json',str(output)],capture_output=True,text=True,check=True,timeout=15)
                    kinds={stream['codec_type'] for stream in json.loads(probe.stdout)['streams']}
                    self.assertEqual(kinds,{'video','audio'})
                log=(data/'sessions'/job/'render.log').read_text(encoding='utf-8')
                for phase in ('resource_wait','engine_lock','process_lock','concat','audio_extract','transcription','framing','encode','persist'):
                    self.assertIn(f'phase={phase}',log)
                self.assertFalse((data/'sessions'/job/'render-backlog.json').exists())
            finally:
                if proc.poll() is None:
                    proc.send_signal(getattr(__import__('signal'),'SIGINT'))
                    try:proc.wait(timeout=6)
                    except subprocess.TimeoutExpired:
                        proc.terminate();proc.wait(timeout=5)


if __name__=='__main__':
    unittest.main()
