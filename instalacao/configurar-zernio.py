"""Valida a própria conta; não envia mídia e nunca imprime a chave."""
import getpass
import os
import sys
from pathlib import Path

def main():
    os.umask(0o077)
    pub = Path.home() / "CortaLive-Publisher-Local"
    data = Path.home() / ".cortalive-publisher-local"
    if not (pub / ".kit-revisao").is_file():
        raise SystemExit("Este configurador é exclusivo de instalações novas do kit.")
    account = (pub / ".kit-conta").read_text().strip()
    sys.path.insert(0, str(pub))
    from publisher_local.zernio_send import creator, USERNAME
    if account != USERNAME or account == "sem_publicacao":
        raise SystemExit("Conta não configurada ou divergente. Não foi alterada.")
    dest = data / "zernio.key"
    if dest.exists() or dest.is_symlink():
        raise SystemExit("Chave já existe; não será substituída automaticamente.")
    key = getpass.getpass("Cole sua chave Zernio (não será exibida): ").strip()
    if not key:
        raise SystemExit("Chave vazia.")
    try:
        _, info = creator(key)
    except Exception as exc:
        raise SystemExit("Não foi possível validar a conta: " + type(exc).__name__) from None
    print("Conta validada: @" + account)
    print("Pode publicar:", info.get("creator", {}).get("canPostMore") is True)
    fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "w") as f:
            f.write(key)
            f.flush()
            os.fsync(f.fileno())
    except BaseException:
        dest.unlink(missing_ok=True)
        raise
    print("ZERNIO_CONEXAO_OK — nenhuma mídia enviada.")

if __name__ == "__main__":
    main()
