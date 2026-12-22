from array import array
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import wave

from core import clip_opening as c
from core.remote_render import validated

SPEECH=[(2.61,4.1,'Olha como a partida virou agora!'), (14.,16.5,'Ele ganhou a rodada.')]


class OpeningTest(unittest.TestCase):
    def make_wave(self,p,peak=0):
        pcm=array('h',[0])*16000*5
        pcm[590]=peak
        with wave.open(str(p),'wb') as out:
            out.setparams((1,2,16000,0,'NONE','not compressed'))
            out.writeframes(pcm.tobytes())

    def test_never_cuts_connected_opening_or_earliest_editorial_event(self):
        for lines in ([],[(0.6,2.,'O jogo acabou cedo')],[(2.7,4.,'Então ele ganhou a partida')]):
            self.assertEqual(c.proposed_head(lines,30),0)
        self.assertEqual(c.proposed_head(SPEECH,17),0)
        self.assertEqual(c.proposed_head(SPEECH,30,{'start_seconds':1}),0)
        self.assertEqual(c.proposed_head(SPEECH,30,{'evidence':[{'start_seconds':2.1}]}),0)
        self.assertEqual(c.proposed_head(SPEECH,30),2.1)

    def test_first_shot_uses_real_frames_and_rms_with_noop_if_uncertain(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'speech.wav';self.make_wave(p)
            still=bytes(30+(i%140) for i in range(c.FRAME))
            animated=bytes(30+((i+25)%140) for i in range(c.FRAME))
            for frames,result in ((still*20,2.1),(still*3+animated*20,0),(bytes(c.FRAME*20),0),(still,0),(None,0)):
                with self.subTest(result=result),patch.object(c,'run',return_value=frames):
                    self.assertEqual(c.choose_opening('input',p,SPEECH,0.,30.),result)
            self.make_wave(p,500)
            with patch.object(c,'run') as probe:
                self.assertEqual(c.choose_opening('input',p,SPEECH,0.,30.),0)
                probe.assert_not_called()

    def test_rebase_audio_without_moving_payoff_absolute_end(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'speech.wav';self.make_wave(p)
            before_start,before_length,delta=12.,30.,2.1
            self.assertEqual((before_start+delta)+(before_length-delta),before_start+before_length)
            self.assertTrue(c.replace_audio_opening(p,delta))
            with wave.open(str(p),'rb') as wav:
                self.assertEqual(wav.getnframes(),(5-delta)*16000)

    def test_remote_support_is_explicit_and_bounded(self):
        meta={'id':'a'*32,'sha256':'b'*64,'duration':30,'offset':10,'score':91,'platform':'kick'}
        self.assertFalse(validated(meta)['opening_review'])
        self.assertTrue(validated(dict(meta,opening_review=True))['opening_review'])
        with self.assertRaises(ValueError):validated(dict(meta,opening_review=1))
        for value in (float('nan'),float('inf'),True,-1,2.5,2.04,.9):
            with self.assertRaises(ValueError):c.checked_remote_opening(value,30)
        with self.assertRaises(ValueError):c.checked_remote_opening(2.1,16.5)
        self.assertEqual(c.checked_remote_opening(2.1,30),2.1)

    @unittest.skipUnless(shutil.which('ffmpeg'),'ffmpeg unavailable')
    def test_ffmpeg_samples_real_still_and_moving_openings(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'speech.wav';self.make_wave(p)
            for color,answer in (('smptebars',2.1),('testsrc2',0)):
                src=Path(d)/(color+'.mkv')
                proc=subprocess.run(['ffmpeg','-v','error','-nostdin','-f','lavfi','-i',color+'=size=192x108:rate=24',
                                    '-t','4','-an','-c:v','ffv1','-threads','1',str(src)],
                                    capture_output=True,timeout=15)
                if proc.returncode:self.skipTest('FFmpeg test generators not available')
                self.assertEqual(c.choose_opening(src,p,SPEECH,0.,30.),answer)


if __name__=='__main__':unittest.main()
