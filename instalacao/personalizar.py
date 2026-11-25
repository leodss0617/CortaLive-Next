"""Personalização apenas em diretórios temporários de uma instalação nova."""
import re
import sys
from pathlib import Path

def personalize(runtime, publisher, account):
    if not re.fullmatch(r"[a-z0-9_.]{2,24}", account):
        raise ValueError("Nome de usuário inválido.")
    changes = []
    for root in (runtime, publisher):
        changes.extend([
            (root / "publisher_local/zernio_send.py", "USERNAME='clipesd.s.s'", f"USERNAME='{account}'"),
            (root / "publisher_local/ui_api.py", "'username':'clipesd.s.s'", f"'username':'{account}'"),
        ])
    changes.append((runtime / "web/index.html", "TikTok · @clipesd.s.s", f"TikTok · @{account}"))
    output = []
    for path, before, after in changes:
        original = path.read_text(encoding="utf-8")
        if original.count(before) != 1:
            raise ValueError("Revisão inesperada: " + str(path))
        updated = original.replace(before, after)
        if path.suffix == ".py":
            compile(updated, str(path), "exec")
        output.append((path, updated))
    for path, updated in output:
        path.write_text(updated, encoding="utf-8")

if __name__ == "__main__":
    runtime, publisher = map(Path, sys.argv[1:3])
    expected = Path.home()
    if runtime.parent != publisher.parent or not runtime.parent.name.startswith(".cortalive-install.") or runtime.parent.parent != expected or runtime.name != "runtime" or publisher.name != "publisher":
        raise SystemExit("Use somente o instalador de uma instalação nova.")
    personalize(runtime, publisher, sys.argv[3])
