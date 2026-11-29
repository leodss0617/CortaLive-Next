"""Cross-process lock for CortaLive-owned heavy work."""
from __future__ import annotations

import os
import threading
from contextlib import contextmanager
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows engine; publisher-local inference runs on Termux.
    fcntl = None


class WorkUnavailable(BlockingIOError):
    """Heavy work must defer to the engine or available physical RAM."""


_RESOURCE_MODE = None
_RESOURCE_MODE_LOCK = threading.Lock()

def _resource_mode():
    global _RESOURCE_MODE
    if _RESOURCE_MODE is None:
        with _RESOURCE_MODE_LOCK:
            if _RESOURCE_MODE is None:
                from .resource_mode import ResourceMode
                _RESOURCE_MODE = ResourceMode(Path.home()/'.cortalive-termux'/'resource-mode.json')
    return _RESOURCE_MODE

def require_adaptive_work(resource_mode=None):
    mode = resource_mode if resource_mode is not None else _resource_mode()
    if not mode.admit_work():
        raise WorkUnavailable('Pressão de memória alta ou indisponível; trabalho pesado adiado.')


def available_ram_kb():
    try:
        for line in Path('/proc/meminfo').read_text().splitlines():
            if line.startswith('MemAvailable:'):
                return int(line.split()[1])
    except (OSError, ValueError, IndexError):
        pass
    return None


def _check_memory(min_available_kb, memory_reader):
    if min_available_kb is None:
        return
    available = memory_reader()
    if available is None or available < min_available_kb:
        raise WorkUnavailable('RAM física disponível abaixo do mínimo; análise adiada.')


def _lock(fd, blocking):
    if fcntl is not None:
        fcntl.flock(fd, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        return
    import msvcrt
    os.lseek(fd, 0, os.SEEK_SET)
    try:
        msvcrt.locking(fd, msvcrt.LK_LOCK if blocking else msvcrt.LK_NBLCK, 1)
    except OSError as exc:
        if not blocking:
            raise WorkUnavailable('Motor ocupado com outro trabalho pesado; análise adiada.') from exc
        raise


def _unlock(fd):
    if fcntl is not None:
        fcntl.flock(fd, fcntl.LOCK_UN)
        return
    import msvcrt
    os.lseek(fd, 0, os.SEEK_SET)
    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)


@contextmanager
def heavy_work_slot(path, *, blocking=False, min_available_kb=None,
                    memory_reader=available_ram_kb, check=None, resource_mode=None):
    """Hold the shared engine lock; publisher callers should use nonblocking mode."""
    if check is not None:
        check()
    _check_memory(min_available_kb, memory_reader)
    require_adaptive_work(resource_mode)
    path = Path(path)
    fd = os.open(path, os.O_CREAT | os.O_RDWR | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    acquired = False
    try:
        try:
            os.fchmod(fd, 0o600)
        except (AttributeError, OSError):
            pass
        if fcntl is None and os.fstat(fd).st_size == 0:
            os.write(fd, b'\0')
        try:
            _lock(fd, blocking)
        except BlockingIOError as exc:
            raise WorkUnavailable('Motor ocupado com outro trabalho pesado; análise adiada.') from exc
        acquired = True
        if check is not None:
            check()
        _check_memory(min_available_kb, memory_reader)
        require_adaptive_work(resource_mode)
        yield
    finally:
        if acquired:
            _unlock(fd)
        os.close(fd)
