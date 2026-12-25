"""Keep disk-pressure and stalled-encoder failures bounded and recoverable."""
from contextlib import contextmanager
import errno
from pathlib import Path
import shutil

from .disk_guard import minimum_free_gb_from_environment
from .heavy_work import WorkUnavailable

DISK_WAIT = 'Espaço insuficiente para renderizar; corte preservado para nova tentativa'


def required_free(files, duration, reserve):
    reserve = minimum_free_gb_from_environment(reserve)
    raw_bytes = sum(Path(x).stat().st_size for x in files)
    scratch_bytes = raw_bytes + int(max(0., min(600., float(duration)))*4*1024**2)
    return int(reserve*1024**3) + max(512*1024**2, scratch_bytes)


def check_available(path, files, duration, reserve):
    if shutil.disk_usage(path).free < required_free(files, duration, reserve):
        raise WorkUnavailable(DISK_WAIT)


def disk_full(exc):
    message = str(exc).casefold()
    return (isinstance(exc, OSError) and exc.errno in (errno.ENOSPC, errno.EDQUOT)
            or any(s in message for s in ('no space left on device', 'database or disk is full',
                'disk quota exceeded', 'reserva mínima de espaço em disco')))


@contextmanager
def defer_on_disk_full():
    try:
        yield
    except (OSError, RuntimeError) as exc:
        if disk_full(exc):
            raise WorkUnavailable(DISK_WAIT) from exc
        raise


class EncodeBudget:
    def __init__(self, start, seconds):
        self.deadline = start+max(160.,float(seconds)*2.5)
        self.last_change = start
        self.progress = 0.
        self.extended = False

    def expired(self, now, ratio):
        if ratio>self.progress:
            self.progress, self.last_change = ratio, now
        if now<self.deadline:
            return False
        if not self.extended and .80<=self.progress<1. and now-self.last_change<=8.:
            self.deadline += 60.
            self.extended = True
            return False
        return True
