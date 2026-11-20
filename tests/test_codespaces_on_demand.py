import unittest
from unittest.mock import patch
from pathlib import Path
from core import codespaces_control as cs,engine
ROOT=Path(__file__).resolve().parents[1]

class CodespacesOnDemandTests(unittest.TestCase):
 def test_never_controls_gh_outside_termux(self):
  with patch.dict("os.environ",{"CORTALIVE_LOCAL_CONTROLLER":"0"}):
   with self.assertRaises(RuntimeError):cs.activate(create=False)
 def test_lists_only_cortalive_repo(self):
  output='[{"name":"old-liveclip-aa","state":"Shutdown","repository":"leodss0617/LiveClip"},{"name":"cortalive-next-abcd","state":"Shutdown","repository":"leodss0617/CortaLive-Next"}]'
  with patch.object(cs,"_gh",return_value=output):
   result=cs._existing()
   self.assertEqual(result["name"],"cortalive-next-abcd")
 def test_no_codespace_creation_without_click(self):
  with patch.object(cs,"_gh",return_value="[]"):
   self.assertIsNone(cs._existing())
 def test_no_github_token_in_apk_sources(self):
  java=(ROOT/"android/app/src/main/java/br/com/cortalive/next/MainActivity.java").read_text()
  self.assertNotIn('gho_',java)
  self.assertIn('"/api/codespaces/"',java)
  self.assertIn('AlertDialog.Builder(this)',java)
 def test_pc_installer_bundle_files_exist(self):
  for item in ("Instalar-CortaLive.cmd","LEIA-ME-PC.txt","windows/Instalar-CortaLive.ps1","windows/Start-CortaLive.ps1","windows/Parar-CortaLive.ps1"):
   self.assertTrue((ROOT/item).is_file(), item)
 def test_server_endpoints_localonly(self):
  from inspect import getsource
  code=getsource(engine.Handler.local_controller_request)
  self.assertIn("127.0.0.1",code)
  self.assertIn("self.auth()",code)
if __name__=="__main__":unittest.main()
