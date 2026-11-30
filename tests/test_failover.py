import json
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
class FailoverTests(unittest.TestCase):
 def test_server_scripts_present(self):
  self.assertTrue((ROOT/'scripts/termux-server.sh').exists())
  self.assertTrue((ROOT/'scripts/start-codespace.sh').exists())
 def test_codespace_config(self):
  with (ROOT/'.devcontainer/devcontainer.json').open() as f:c=json.load(f)
  self.assertIn(8766,c['forwardPorts'])
  self.assertIn('setup-codespace.sh',c['postCreateCommand'])
 def test_android_motor_choice_no_silent_switch(self):
  java=(ROOT/'android/app/src/main/java/br/com/cortalive/next/MainActivity.java').read_text()
  self.assertIn('modeName(preferred())',java)
  self.assertIn('return TERMUX',java)
  self.assertIn('rememberPairing(String key)',java)
  self.assertIn('key_"+pairingProfile()',java)
  self.assertNotIn('new String[]{"pc","termux","codespaces"}',java)
  self.assertIn('addEngineOption(choices,"🔀 Híbrido Termux + VPS"',java)
  self.assertIn('return TERMUX',java)
 def test_local_server_keeps_key(self):
  bash=(ROOT/'scripts/termux-server.sh').read_text()
  self.assertIn('127.0.0.1',bash)
  self.assertIn('CORTALIVE_DATA',bash)
if __name__=='__main__':unittest.main()
