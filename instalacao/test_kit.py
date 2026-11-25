"""Offline validation against the exact distribution revision."""
import ast
import importlib.util
import subprocess
import tempfile
import unittest
from pathlib import Path
from shutil import copytree

ROOT=Path(__file__).resolve().parent.parent
REV="ed498a23367edff41ee881419a62a3177a0e460d"
spec=importlib.util.spec_from_file_location("personalizar",ROOT/"instalacao/personalizar.py")
personalizar=importlib.util.module_from_spec(spec)
spec.loader.exec_module(personalizar)

class KitTests(unittest.TestCase):
    def test_real_revision_and_custom_account(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            archive=root/"stable.tar"
            with archive.open("wb") as stream:
                subprocess.run(["git","-C",str(ROOT),"archive",REV,"core","web","assets","scripts","publisher_local"],stdout=stream,check=True)
            runtime=root/"runtime"
            runtime.mkdir()
            subprocess.run(["tar","-xf",str(archive),"-C",str(runtime)],check=True)
            publisher=root/"publisher"
            publisher.mkdir()
            copytree(runtime/"publisher_local",publisher/"publisher_local")
            before={p.relative_to(runtime):p.read_bytes() for p in runtime.rglob("*") if p.is_file()}
            personalizar.personalize(runtime,publisher,"novo_canal")
            changed={p.relative_to(runtime) for p in runtime.rglob("*") if p.is_file() and p.read_bytes()!=before[p.relative_to(runtime)]}
            self.assertEqual(changed,{Path("publisher_local/zernio_send.py"),Path("publisher_local/ui_api.py"),Path("web/index.html")})
            for target in (runtime,publisher):
                code=(target/"publisher_local/zernio_send.py").read_text()
                self.assertIn("USERNAME='novo_canal'",code)
                ast.parse(code)
                self.assertIn("'username':'novo_canal'",(target/"publisher_local/ui_api.py").read_text())
            self.assertIn("TikTok · @novo_canal",(runtime/"web/index.html").read_text())
            self.assertEqual((runtime/"core/engine.py").read_bytes(),before[Path("core/engine.py")])
            self.assertTrue((runtime/"scripts/termux-boot-entry.sh").stat().st_mode&0o100)
            self.assertFalse(any(p.name in ("token.txt","zernio.key","next.sqlite3","queue.sqlite3") for p in runtime.rglob("*")))
    def test_invalid_account_rejected(self):
        with self.assertRaises(ValueError):
            personalizar.personalize(Path("/does-not-exist"),Path("/does-not-exist"),"a';evil")
    def test_links_and_revision(self):
        guide=(ROOT/"README.md").read_text()
        self.assertIn(REV,guide)
        self.assertIn(REV,(ROOT/"instalacao/instalar.sh").read_text())
        for name in ("01-downloads","02-instalacao-android","03-publicacoes","04-manual","05-ajuda","06-estrutura"):
            self.assertIn("docs/"+name+".md",guide)
            self.assertTrue((ROOT/"docs"/(name+".md")).is_file())

if __name__=="__main__":
    unittest.main(verbosity=2)
