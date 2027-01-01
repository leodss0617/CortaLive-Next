import unittest
from core import narrative_observer
class NarrativeObserverTests(unittest.TestCase):
 def test_empty_remains_unknown(self):
  r=narrative_observer.observe_speech([],90)
  self.assertEqual(r['speech_state'],'NO_SPEECH');self.assertIsNone(r['proposed_end']);self.assertFalse(r['story_complete']);self.assertFalse(r['publish_authorized'])
 def test_unresolved_does_not_make_a_final(self):
  r=narrative_observer.observe_speech([(25,36,'Ainda não resolvemos o problema.'),(40,50,'Vamos continuar tentando.')],120)
  self.assertEqual(r['speech_state'],'UNCONFIRMED');self.assertIsNone(r['proposed_end'])
 def test_reuses_existing_spoken_candidate_but_no_authority(self):
  r=narrative_observer.observe_speech([(35,40,'A corrida de carros terminou.'),(43,48,'Mudando de assunto, vamos cozinhar arroz.')],120)
  self.assertAlmostEqual(r['proposed_end'],41.1);self.assertFalse(r['story_complete']);self.assertFalse(r['publish_authorized'])
 def test_only_explicit_streamer_visual_probe(self):
  self.assertTrue(narrative_observer.supports_visual('https://kick.com/elgatowin'))
  for u in ['https://kick.com/renato','https://evil.invalid/elgatowin','https://kick.com/elgatowin-fan','https://kick.com/other?x=elgatowin']:
   self.assertFalse(narrative_observer.supports_visual(u))
 def test_other_channels_never_decode(self):
  r=narrative_observer.observe('https://kick.com/renato','/no/such/file',0,120,[(5,6,'oi')]);self.assertEqual(r['visual_state'],'NOT_APPLICABLE');self.assertFalse(r['story_complete'])
 def test_missing_source_cannot_approve(self):
  r=narrative_observer.observe('https://kick.com/elgatowin','/no/such/file',0,120,[]);self.assertEqual(r['visual_state'],'UNAVAILABLE');self.assertFalse(r['publish_authorized'])
