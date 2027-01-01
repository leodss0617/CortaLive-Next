from pathlib import Path
from contextlib import nullcontext
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
import unittest,wave
from core import engine,clip_variants

PHRASE=("O equipamento apresentou um erro depois da atualização. "
        "A conexão foi interrompida durante o teste e o técnico explicou "
        "que continuaria usando o aparelho pelo cabo até que a rede voltasse a funcionar.")
assert 165<len(PHRASE)<=250

class LongSpeechContextTests(unittest.TestCase):
    def run_rows(self, rows, story_words=False):
        with TemporaryDirectory() as temp:
            path=Path(temp)/'speech.wav'
            with wave.open(str(path),'wb') as out:
                out.setparams((1,2,16000,0,'NONE','not compressed'))
                out.writeframes(b'\0\0'*16000*20)
            fake=SimpleNamespace(transcribe=lambda *a,**kw:(iter(rows),None))
            with patch.dict(engine.os.environ,{'CORTALIVE_TRANSCRIBE':'1','CORTALIVE_WHISPER_MODEL':'fixture'}), patch.dict(engine.MODEL_CACHE,{'fixture':fake}),patch.object(engine,'_bounded_rlock',return_value=nullcontext()):
                return engine.transcribe(path,story_words=story_words)
    def segment(self,text,prob=-.51,no_speech=.1):
        return SimpleNamespace(text=text,start=2.,end=17.,avg_logprob=prob,no_speech_prob=no_speech,words=[])
    def test_full_meaningful_long_statement_keeps_exact_text_and_times(self):
        self.assertEqual(self.run_rows([self.segment(PHRASE)]),[(2.,17.,PHRASE)])
    def test_story_probe_keeps_statement_without_inventing_word_times(self):
        self.assertEqual(self.run_rows([self.segment(PHRASE)],story_words=True),[(2.,17.,PHRASE)])
    def test_variant_preserves_original_exact_statement(self):
        self.assertEqual(clip_variants.speech_lines([(2.,17.,PHRASE)],20),[(2.,17.,PHRASE)])
    def test_low_confidence_and_noise_still_rejected(self):
        self.assertEqual(self.run_rows([self.segment(PHRASE,prob=-1.2),self.segment(PHRASE,no_speech=.9),self.segment("teste "*40)]),[])
    def test_malformed_oversize_still_rejected(self):
        self.assertEqual(self.run_rows([self.segment(PHRASE+" "+PHRASE)]),[])
if __name__=='__main__':unittest.main()
