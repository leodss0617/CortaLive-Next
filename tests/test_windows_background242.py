import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

class WindowsBackgroundTests(unittest.TestCase):
 def test_installer_requires_consent_and_pairing_key(self):
  s=(ROOT/'windows/Instalar-CortaLive.ps1').read_text(encoding='utf-8')
  self.assertIn('Autorizar instalacao',s) if False else self.assertIn('Deseja configurar este computador',s)
  self.assertIn('Read-Host',s)
  self.assertIn('-AsSecureString',s)
  self.assertIn('token.txt',s)
  self.assertIn('Security.Cryptography.RandomNumberGenerator',s)
  self.assertIn('Gerenciar-CortaLive.cmd',s)
 def test_worker_without_visible_ui(self):
  s=(ROOT/'windows/Start-CortaLive.ps1').read_text(encoding='utf-8')
  self.assertIn('pythonw.exe',s)
  self.assertIn('-WindowStyle Hidden',s)
  self.assertIn('core.engine',s)
  self.assertNotIn('Start-Process -FilePath explorer.exe',s)
 def test_autostart_uses_user_startup_folder(self):
  s=(ROOT/'windows/Instalar-CortaLive.ps1').read_text(encoding='utf-8')
  self.assertIn("GetFolderPath('Startup')",s)
  self.assertIn('CortaLive-Worker.vbs',s)
  self.assertIn('Set-Content -Path $vbs',s)
 def test_can_stop_without_deleting_clips(self):
  uninstall=(ROOT/'windows/Desinstalar-CortaLive.ps1').read_text(encoding='utf-8')
  self.assertIn('Remove-Item $startup',uninstall)
  self.assertIn('Parar-CortaLive.ps1',uninstall)
  self.assertNotIn('Remove-Item -Recurse',uninstall)
 def test_control_is_visible_when_requested(self):
  self.assertTrue((ROOT/'Gerenciar-CortaLive.cmd').is_file())

if __name__=='__main__':unittest.main()
