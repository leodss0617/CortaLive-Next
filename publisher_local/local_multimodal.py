"""Opt-in offline mtmd pilot. Nothing calls this module unless explicitly enabled."""
import contextlib
import json
import os
import struct
import sqlite3
import subprocess
import tarfile
import tempfile
import time
import zlib
import urllib.request
from pathlib import Path

from publisher_local.queue_local import HOME, SOURCE, connect_source

PILOT_MARKER = HOME / 'llama-mtmd.pilot'
BINARY = HOME / 'bin' / 'llama-mtmd-cli'
MODEL = HOME / 'models' / 'SmolVLM2-500M-Video-Instruct-Q8_0.gguf'
MMPROJ = HOME / 'models' / 'mmproj-SmolVLM2-500M-Video-Instruct-Q8_0.gguf'
ACTIVE_STATES = ('QUEUED', 'CONNECTING', 'CAPTURING', 'RECONNECTING', 'ANALYZING', 'RENDERING')
MIN_AVAILABLE_KB = 4_000_000
BENCHMARK_ABORT_FLOOR_KB = 2_000_000
BENCHMARK_TIMEOUT = 90
BENCHMARK_MAX_TOKENS = 16
MAX_FRAMES = 3
FRAME_TIMEOUT = 60
INFERENCE_TIMEOUT = 90
TOTAL_TIMEOUT = 240


def pilot_enabled(home=HOME):
    home = Path(home)
    binary = home / 'bin' / 'llama-mtmd-cli'
    return ((home / 'llama-mtmd.pilot').is_file() and binary.is_file()
            and os.access(binary, os.X_OK))


def memory_available_kb(meminfo=Path('/proc/meminfo')):
    try:
        return next(int(line.split()[1]) for line in Path(meminfo).read_text().splitlines()
                    if line.startswith('MemAvailable:'))
    except (OSError, ValueError, StopIteration, IndexError):
        return None


def memory_ok(meminfo=Path('/proc/meminfo')):
    available = memory_available_kb(meminfo)
    return available is not None and available >= MIN_AVAILABLE_KB


def _png_chunk(kind, data):
    body = kind + data
    return struct.pack('>I', len(data)) + body + struct.pack('>I', zlib.crc32(body) & 0xffffffff)


def _synthetic_png(width=64, height=64):
    row = b'\x00' + bytes((24, 112, 180)) * width
    pixels = row * height
    return (b'\x89PNG\r\n\x1a\n'
            + _png_chunk(b'IHDR', struct.pack('>2I5B', width, height, 8, 2, 0, 0, 0))
            + _png_chunk(b'IDAT', zlib.compress(pixels))
            + _png_chunk(b'IEND', b''))


def _process_rss_kb(pid):
    try:
        status = Path(f'/proc/{pid}/status').read_text()
        return next(int(line.split()[1]) for line in status.splitlines()
                    if line.startswith('VmRSS:'))
    except (OSError, ValueError, StopIteration, IndexError):
        return None


def _authenticated_status(home=HOME):
    """Read only the local engine's status; never log or return its contents to users."""
    token_path = Path.home() / '.cortalive-termux' / 'token.txt'
    token = token_path.read_text(encoding='utf-8').strip()
    if not token:
        return None
    request = urllib.request.Request(
        'http://127.0.0.1:8766/api/status',
        headers={'Cookie': 'cortalive_session=' + token},
    )
    with urllib.request.urlopen(request, timeout=5) as response:
        if response.status != 200:
            return None
        return json.load(response)


def _status_is_idle(payload):
    if not isinstance(payload, dict) or payload.get('engine_online') is not True:
        return False
    try:
        from scripts.termux_update_guard import api_status_is_idle
        return api_status_is_idle(payload)
    except (ImportError, TypeError, ValueError):
        return False


def runtime_idle(source, status_reader=_authenticated_status):
    """Fail closed on real DB counts and authenticated API capture/render counts."""
    source = Path(source)
    try:
        with contextlib.closing(connect_source(source)) as db:
            tables = {row[0] for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            if not {'jobs', 'marks'} <= tables:
                return False
            slots = ','.join('?' for _ in ACTIVE_STATES)
            if db.execute('SELECT COUNT(*) FROM jobs WHERE state IN (' + slots + ')',
                          ACTIVE_STATES).fetchone()[0] != 0:
                return False
            if db.execute("SELECT COUNT(*) FROM marks WHERE status IN ('pending','rendering')").fetchone()[0] != 0:
                return False
        return _status_is_idle(status_reader())
    except (OSError, sqlite3.Error, TimeoutError, ValueError, TypeError):
        return False


def _run_captured(command, timeout, check, *, meminfo=Path('/proc/meminfo'),
                  abort_floor_kb=None, metrics=None):
    check()
    try:
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, text=True)
    except OSError as exc:
        raise RuntimeError('runtime local indisponível') from exc
    deadline = time.monotonic() + timeout
    try:
        while True:
            check()
            available = memory_available_kb(meminfo)
            rss = _process_rss_kb(process.pid)
            if metrics is not None:
                if available is not None:
                    previous = metrics.get('min_available_kb')
                    metrics['min_available_kb'] = available if previous is None else min(previous, available)
                if rss is not None:
                    metrics['peak_rss_kb'] = max(metrics.get('peak_rss_kb', 0), rss)
            if abort_floor_kb is not None and (available is None or available < abort_floor_kb):
                raise RuntimeError('benchmark abortado pelo limite de memória disponível')
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise subprocess.TimeoutExpired(command, timeout)
            try:
                output, _ = process.communicate(timeout=min(1, remaining))
                break
            except subprocess.TimeoutExpired:
                continue
        if process.returncode:
            raise RuntimeError('runtime local retornou falha')
        check()
        return output.strip()
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def benchmark_synthetic(home=HOME, *, source=SOURCE, status_reader=_authenticated_status,
                        meminfo=Path('/proc/meminfo'), idle_check=None, runner=None):
    """Run one bounded synthetic-image inference directly; never enables the worker."""
    home = Path(home)
    binary = home / 'bin' / 'llama-mtmd-cli'
    model = home / 'models' / MODEL.name
    mmproj = home / 'models' / MMPROJ.name
    if not memory_ok(meminfo):
        raise RuntimeError('memória disponível abaixo do guard inicial de 4 GB')
    if not binary.is_file() or not os.access(binary, os.X_OK):
        raise FileNotFoundError('executável local do benchmark ausente')
    if not model.is_file() or not mmproj.is_file():
        raise FileNotFoundError('modelos oficiais Q8_0 do benchmark ausentes')
    if idle_check is None:
        idle_check = lambda: runtime_idle(source, status_reader)
    if not idle_check():
        raise RuntimeError('captura ou renderização ativa; benchmark cancelado')
    available = memory_available_kb(meminfo)
    metrics = {'min_available_kb': available, 'peak_rss_kb': 0}
    started = time.monotonic()

    def check():
        if not idle_check():
            raise RuntimeError('captura ou renderização ativa; benchmark cancelado')
        current = memory_available_kb(meminfo)
        if current is None or current < BENCHMARK_ABORT_FLOOR_KB:
            raise RuntimeError('benchmark abortado pelo limite de memória disponível')

    with tempfile.TemporaryDirectory(prefix='llama-mtmd-bench-', dir=home) as work:
        image = Path(work) / 'synthetic-64x64.png'
        image.write_bytes(_synthetic_png())
        if image.stat().st_size > 16_384:
            raise RuntimeError('imagem sintética excedeu o limite de 16 KiB')
        command = ['nice', '-n', '15', str(binary), '-m', str(model), '--mmproj', str(mmproj),
                   '--image', str(image), '-p', 'Descreva a cor da imagem em poucas palavras.',
                   '-n', str(BENCHMARK_MAX_TOKENS), '--no-mmproj-offload']
        if runner is None:
            output = _run_captured(command, BENCHMARK_TIMEOUT, check, meminfo=meminfo,
                                   abort_floor_kb=BENCHMARK_ABORT_FLOOR_KB, metrics=metrics)
        else:
            output = runner(command, BENCHMARK_TIMEOUT, check)
    return {'output': output, 'elapsed_seconds': round(time.monotonic() - started, 3),
            **metrics}


def infer_frames(video, work_dir, binary=BINARY, model=MODEL, mmproj=MMPROJ,
                 runner=_run_captured, check=lambda: None):
    """Sample at most three frames and infer sequentially; runner is injectable for offline tests."""
    video, work_dir = Path(video), Path(work_dir)
    binary, model, mmproj = Path(binary), Path(model), Path(mmproj)
    if not video.is_file() or not binary.is_file() or not model.is_file() or not mmproj.is_file():
        raise FileNotFoundError('entrada local do piloto ausente')
    deadline = time.monotonic() + TOTAL_TIMEOUT
    def guarded_check():
        check()
        if time.monotonic() >= deadline:
            raise TimeoutError('tempo total do piloto excedido')
    with tempfile.TemporaryDirectory(prefix='mtmd-pilot-', dir=work_dir) as temporary:
        pattern = str(Path(temporary) / 'frame-%02d.jpg')
        runner(['nice', '-n', '15', 'ffmpeg', '-nostdin', '-v', 'error', '-threads', '1',
                '-i', str(video), '-vf', 'fps=1/20,scale=768:-2', '-frames:v', str(MAX_FRAMES),
                '-threads', '1', pattern], min(FRAME_TIMEOUT, TOTAL_TIMEOUT), guarded_check)
        frames = sorted(Path(temporary).glob('frame-*.jpg'))[:MAX_FRAMES]
        results = []
        for frame in frames:
            guarded_check()
            prompt = ('Descreva objetivamente apenas o que aparece neste quadro, em uma frase curta '
                      'em português. Não suponha contexto ausente nem invente falas.')
            output = runner(['nice', '-n', '15', str(binary), '-m', str(model), '--mmproj', str(mmproj),
                             '--image', str(frame), '-p', prompt, '-n', '64', '--no-mmproj-offload'],
                            min(INFERENCE_TIMEOUT, max(1, deadline - time.monotonic())), guarded_check)
            if output:
                results.append(output[:600])
        return results


def infer_clip(q, video, row, *, status_reader=_authenticated_status, runner=_run_captured):
    """Pilot entry point. Returns suggestions only; never writes approvals or publishes."""
    if not pilot_enabled():
        return None
    from publisher_local.context_audio import audio_slot_available
    from publisher_local.queue_local import clip_path, digest
    from publisher_local.zernio_send import init_submissions
    init_submissions(q.db)

    if not memory_ok():
        raise RuntimeError('memória disponível abaixo do guard inicial de 4 GB')
    if not runtime_idle(q.source, status_reader):
        raise RuntimeError('captura, renderização ou memória ocupada')

    def check():
        if not pilot_enabled() or not audio_slot_available(q.source):
            raise RuntimeError('piloto pausado por segurança')
        available = memory_available_kb()
        if available is None or available < BENCHMARK_ABORT_FLOOR_KB:
            raise RuntimeError('inferência abortada pelo limite de memória disponível')
        if not runtime_idle(q.source, status_reader):
            raise RuntimeError('captura ou renderização ativa')
        if q.db.execute("SELECT 1 FROM zernio_submissions WHERE clip_id=?", (row['id'],)).fetchone():
            raise RuntimeError('clipe já aprovado')
    source_path = clip_path(q.source, Path(video).name)
    check()
    if digest(source_path) != row['digest']:
        raise RuntimeError('clipe alterado')
    results = infer_frames(source_path, q.home, runner=runner, check=check)
    check()
    if digest(source_path) != row['digest']:
        raise RuntimeError('clipe alterado')
    return results


def elf_is_arm64(data):
    return (len(data) >= 20 and data[:4] == b'\x7fELF' and data[4] == 2
            and data[5] in (1, 2) and int.from_bytes(data[18:20], 'little' if data[5] == 1 else 'big') == 183)


def _parse_checksums(text, files):
    expected = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) != 2 or len(parts[0]) != 64:
            raise ValueError('manifesto SHA-256 inválido')
        name = parts[1].lstrip('*')
        if Path(name).name != name or name not in files:
            raise ValueError('arquivo fora do pacote permitido')
        expected[name] = parts[0].lower()
    if 'llama-mtmd-cli' not in expected:
        raise ValueError('hash do executável ausente')
    import hashlib
    if any(hashlib.sha256(files[name]).hexdigest() != digest for name, digest in expected.items()):
        raise ValueError('checksum do pacote não confere')
    return expected


def install_bundle(home, archive, checksum_file, *, sdk_api, machine):
    """Install into the explicit publisher-local bin path; refuse all collisions."""
    import hashlib
    import re
    home = Path(home)
    target_dir = home / 'bin'
    binary = target_dir / 'llama-mtmd-cli'
    manifest_path = home / 'llama-mtmd-installed.json'
    if home.is_symlink() or target_dir.is_symlink():
        raise ValueError('caminho de instalação simbólico recusado')
    if binary.exists() or binary.is_symlink() or manifest_path.exists() or manifest_path.is_symlink():
        raise FileExistsError('instalação existente preservada')
    if machine != 'aarch64':
        raise ValueError('dispositivo não é ARM64')
    archive = bytes(archive)
    check_text = bytes(checksum_file).decode('ascii').strip().split()
    if len(check_text) < 2 or check_text[0].lower() != hashlib.sha256(archive).hexdigest():
        raise ValueError('checksum externo não confere')
    if Path(check_text[-1]).name != 'llama-mtmd-android-arm64.tar.gz':
        raise ValueError('nome do artefato inesperado')
    files = {}
    allowed = {'llama-mtmd-cli', 'BUILD-INFO.txt', 'DEPENDENCIES.txt', 'SHA256SUMS', 'LICENSE'}
    with tarfile.open(fileobj=__import__('io').BytesIO(archive), mode='r:gz') as bundle:
        for member in bundle.getmembers():
            name = member.name.removeprefix('./')
            if member.isdir():
                continue
            if Path(name).name != name or not (name in allowed or (name.endswith('.so') and name.startswith('lib'))):
                raise ValueError('caminho inesperado no artefato')
            stream = bundle.extractfile(member)
            if not member.isfile() or stream is None:
                raise ValueError('membro inválido no artefato')
            if name in files:
                raise ValueError('arquivo duplicado no artefato')
            files[name] = stream.read()
    build = files.get('BUILD-INFO.txt', b'').decode('utf-8')
    api = re.search(r'Minimum API: android-(\d+)', build)
    if 'ABI: arm64-v8a' not in build or not api or int(sdk_api) < int(api.group(1)):
        raise ValueError('compatibilidade Android/ABI não confere')
    binary_data = files.get('llama-mtmd-cli', b'')
    if not elf_is_arm64(binary_data):
        raise ValueError('executável não é ELF ARM64')
    expected = _parse_checksums(files.get('SHA256SUMS', b'').decode('ascii'), files)
    install_names = ['llama-mtmd-cli'] + sorted(name for name in files if name.endswith('.so'))
    if any(name not in expected for name in install_names):
        raise ValueError('checksum de dependência ausente')
    target_dir.mkdir(parents=True, exist_ok=True)
    created = []
    manifest_created = False
    try:
        for name in install_names:
            target = target_dir / name
            if target.exists() or target.is_symlink():
                raise FileExistsError('dependência existente preservada')
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0)
            fd = os.open(target, flags, 0o700 if name == 'llama-mtmd-cli' else 0o600)
            created.append(name)
            with os.fdopen(fd, 'wb') as stream:
                stream.write(files[name])
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0)
        manifest_fd = os.open(manifest_path, flags, 0o600)
        manifest_created = True
        with os.fdopen(manifest_fd, 'w', encoding='utf-8') as stream:
            stream.write(json.dumps({name: expected[name] for name in created}, sort_keys=True) + '\n')
    except Exception:
        for name in created:
            target = target_dir / name
            if target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest() == expected[name]:
                target.unlink()
        if manifest_created:
            manifest_path.unlink(missing_ok=True)
        raise
    return binary


def uninstall_bundle(home):
    import hashlib
    home = Path(home)
    manifest_path = home / 'llama-mtmd-installed.json'
    if home.is_symlink() or (home / 'bin').is_symlink() or manifest_path.is_symlink():
        raise ValueError('caminho de instalação simbólico recusado')
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    targets = []
    for name, expected in manifest.items():
        if Path(name).name != name:
            raise ValueError('manifesto de instalação inválido')
        target = home / 'bin' / name
        if target.is_symlink() or not target.is_file() or hashlib.sha256(target.read_bytes()).hexdigest() != expected:
            raise ValueError('arquivo instalado foi alterado; nada removido')
        targets.append(target)
    for target in targets:
        target.unlink()
    manifest_path.unlink()
    return len(targets)
