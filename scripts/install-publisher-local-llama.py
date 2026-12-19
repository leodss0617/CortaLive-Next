#!/usr/bin/env python3
"""Reversible installer for a verified llama-mtmd Android ARM64 artifact."""
import argparse
import platform
import subprocess
from pathlib import Path

from publisher_local.local_multimodal import HOME, install_bundle, uninstall_bundle


def android_api():
    try:
        result = subprocess.run(['getprop', 'ro.build.version.sdk'], capture_output=True,
                                text=True, timeout=3, check=True)
        return int(result.stdout.strip())
    except (OSError, ValueError, subprocess.SubprocessError):
        raise SystemExit('Android API não confirmada; instalação cancelada.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', nargs='?', help='llama-mtmd-android-arm64.tar.gz')
    parser.add_argument('checksum', nargs='?', help='arquivo .sha256 do artefato')
    parser.add_argument('--uninstall', action='store_true', help='remover somente arquivos próprios e inalterados')
    args = parser.parse_args()
    if args.uninstall:
        if args.archive or args.checksum:
            parser.error('--uninstall não aceita arquivos de entrada')
        print('Arquivos removidos:', uninstall_bundle(HOME))
        return
    if not args.archive or not args.checksum:
        parser.error('informe o pacote e o arquivo .sha256')
    target = install_bundle(HOME, Path(args.archive).read_bytes(), Path(args.checksum).read_bytes(),
                            sdk_api=android_api(), machine=platform.machine().lower())
    print('Instalado em:', target)
    print('O piloto continua desativado; nenhum runtime foi iniciado.')


if __name__ == '__main__':
    main()
