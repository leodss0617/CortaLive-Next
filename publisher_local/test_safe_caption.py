import unittest
from publisher_local.safe_caption import conservative_caption,literal_action
from publisher_local.local_writer import validate
import json

class SafeCaptionTests(unittest.TestCase):
    evidence='Pra eu ter vendido uns outros expórios, mas não tem problema consigo pegar alguns e liberar aquele carro.'
    def test_real_transcript(self):
        out=conservative_caption('gabepeixe',self.evidence)
        self.assertIn('liberar aquele carro',out['titulo'].lower())
        self.assertIn('liberar aquele carro',out['descricao'])
        self.assertNotIn('vender o carro',out['titulo'])
        self.assertIn('#Carros',out['hashtags'])
        self.assertNotIn('#GTA',out['hashtags'])
        self.assertEqual(out['evidencia'],self.evidence)
    def test_other_subject(self):
        self.assertEqual(literal_action('Agora vou resolver esse problema.'),'resolver esse problema')
    def test_motorcycle_intention(self):
        phrase='Onde eu vou ter que pular com essa moto para fazer essa missão da...'
        out=conservative_caption('gabepeixe',phrase)
        self.assertIn('pular de moto',out['titulo'].lower())
        self.assertIn('#Moto',out['hashtags'])
        self.assertIn('#Missao',out['hashtags'])
    def test_short_title(self):
        out=conservative_caption('gabepeixe',self.evidence)
        self.assertLessEqual(len(out['titulo']),48)
        self.assertNotIn('Será que vai conseguir',out['titulo'])
    def test_exploration_from_actual_pilot_phrase(self):
        out=conservative_caption('gabepeixe','Tem uma outra fazenda aqui que dá pra explorar, frog war.')
        self.assertEqual(out['titulo'],'Explorar outra fazenda?')
        self.assertNotIn('frog',out['titulo'].lower())
    def test_exploration_negation(self):
        with self.assertRaises(ValueError):conservative_caption('gabepeixe','Não tem outra fazenda aqui que dá pra explorar.')
    def test_deictic_fragment_is_not_title(self):
        for text in ('Vamos voltar pra cá.', 'Vou fazer esses espolhas aí.'):
            with self.assertRaises(ValueError):conservative_caption('gabepeixe',text)
    def test_whole_transcript_exploration(self):
        text='A fazenda que a gente descobriu. Vamos ver o aeroporto. Tem uma outra fazenda aqui que dá pra explorar.'
        self.assertEqual(conservative_caption('gabepeixe',text)['titulo'],'Exploração: fazenda e aeroporto')
    def test_negation(self):
        self.assertIsNone(literal_action('Eu não consigo liberar aquele carro.'))
    def test_no_clear_action(self):
        with self.assertRaises(ValueError):conservative_caption('gabepeixe','Um momento bastante complicado aconteceu durante a conversa.')
    def test_reject_actual_wrong_outputs(self):
        for desc in ('O campo trecho é o expório e contexto explora sobre uma situação de roubo contra carros em um contexto demissão.',
                     'O trecho descreve uma situação em que o narrador considera comprar um carro para vender exposições.'):
            with self.assertRaises(ValueError):
                validate(json.dumps({'titulo':'Como liberar aquele carro?','descricao':desc,'evidencia':self.evidence}),self.evidence)

if __name__=='__main__':unittest.main()
