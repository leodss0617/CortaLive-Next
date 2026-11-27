"""Opt-in physical-memory and swap pressure gate for CortaLive-owned heavy work."""
from __future__ import annotations
import gc
import json
import os
import threading
import time
from pathlib import Path

MEMORY_KEYS = ('ram_total_kb', 'ram_available_kb', 'swap_total_kb', 'swap_free_kb')
TREND_KEYS = ('pswpin_pages', 'pswpout_pages')
PSI_KEYS = ('psi_some_avg10', 'psi_full_avg10')


def parse_meminfo(contents: str) -> dict:
    values = {}
    for line in contents.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0].rstrip(':') in ('MemTotal', 'MemAvailable', 'SwapTotal', 'SwapFree'):
            try:
                values[parts[0].rstrip(':')] = int(parts[1])
            except ValueError:
                pass
    return {'ram_total_kb': values.get('MemTotal'),
            'ram_available_kb': values.get('MemAvailable'),
            'swap_total_kb': values.get('SwapTotal'),
            'swap_free_kb': values.get('SwapFree')}


def parse_vmstat(contents: str) -> dict:
    values = {}
    for line in contents.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0] in ('pswpin', 'pswpout'):
            try:
                values[parts[0] + '_pages'] = int(parts[1])
            except ValueError:
                pass
    return values


def parse_pressure(contents: str) -> dict:
    values = {}
    for line in contents.splitlines():
        parts = line.split()
        if not parts or parts[0] not in ('some', 'full'):
            continue
        for item in parts[1:]:
            key, sep, value = item.partition('=')
            if sep and key == 'avg10':
                try:
                    values['psi_' + parts[0] + '_avg10'] = float(value)
                except ValueError:
                    pass
    return values


def _read_optional(path, parser):
    try:
        return parser(Path(path).read_text())
    except (OSError, ValueError):
        return {}


def read_meminfo():
    return _read_optional('/proc/meminfo', parse_meminfo)


def read_memory_telemetry():
    values = read_meminfo()
    values.update(_read_optional('/proc/vmstat', parse_vmstat))
    values.update(_read_optional('/proc/pressure/memory', parse_pressure))
    return values


def _proc_kb(path, field):
    try:
        return int(next(line.split()[1] for line in path.read_text().splitlines()
                        if line.startswith(field + ':')))
    except (OSError, ValueError, StopIteration, IndexError):
        return None


def own_process_memory(proc_root='/proc', root_pid=None):
    """Read PSS/RSS/VmSwap only for this process and its discoverable children."""
    root_pid = int(root_pid or os.getpid())
    pending, pids, seen = [root_pid], [], set()
    root = Path(proc_root)
    while pending:
        pid = pending.pop()
        if pid in seen:
            continue
        seen.add(pid)
        folder = root / str(pid)
        pids.append(folder)
        try:
            children = (folder / 'task' / str(pid) / 'children').read_text().split()
            pending.extend(int(child) for child in children if child.isdigit())
        except (OSError, ValueError):
            pass
    rss = pss = swap = 0
    have_rss = have_pss = have_swap = False
    for folder in pids:
        value = _proc_kb(folder / 'status', 'VmRSS')
        if value is not None:
            rss += value; have_rss = True
        value = _proc_kb(folder / 'smaps_rollup', 'Pss')
        if value is not None:
            pss += value; have_pss = True
        value = _proc_kb(folder / 'status', 'VmSwap')
        if value is not None:
            swap += value; have_swap = True
    return {'process_count': len(pids), 'rss_kb': rss if have_rss else None,
            'pss_kb': pss if have_pss else None, 'swap_kb': swap if have_swap else None}


class ResourceMode:
    PAUSE_FLOOR_KB = 1_000_000
    RESUME_GAP_KB = 512_000
    SAMPLE_INTERVAL = 5.0
    SWAP_THRASH_PAGES_PER_SEC = 128
    SWAP_RECOVER_PAGES_PER_SEC = 32

    def __init__(self, state_path, memory_reader=read_memory_telemetry,
                 process_reader=own_process_memory, monotonic=time.monotonic,
                 sample_interval=SAMPLE_INTERVAL):
        self.state_path = Path(state_path)
        self.memory_reader = memory_reader
        self.process_reader = process_reader
        self.monotonic = monotonic
        self.sample_interval = max(1.0, float(sample_interval))
        self._lock = threading.RLock()
        self._condition = threading.Condition(self._lock)
        self._enabled = False
        self._safe_optimization = False
        self._settings_stamp = None
        self._blocked = False
        self._blocked_reason = None
        self._deferred_reason = None
        self._sample_at = None
        self._quiet_swap_samples = 0
        self._metrics = {key: None for key in (*MEMORY_KEYS, *TREND_KEYS, *PSI_KEYS,
                                                'swap_in_pages_per_sec', 'swap_out_pages_per_sec')}
        self._own_metrics = {'process_count': 0, 'rss_kb': None, 'pss_kb': None, 'swap_kb': None}
        try:
            data = json.loads(self.state_path.read_text())
            self._enabled = data.get('enabled') is True
            self._safe_optimization = data.get('safe_optimization') is True
            self._settings_stamp = self.state_path.stat().st_mtime_ns
        except (OSError, ValueError, TypeError):
            pass

    def configure(self, enabled, safe_optimization=False):
        if not isinstance(enabled, bool) or not isinstance(safe_optimization, bool):
            raise ValueError('Opções inválidas')
        with self._condition:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.state_path.with_suffix('.tmp')
            try:
                temp.write_text(json.dumps({'enabled': enabled, 'safe_optimization': safe_optimization}))
                try:
                    os.chmod(temp, 0o600)
                except OSError:
                    pass
                os.replace(temp, self.state_path)
            finally:
                temp.unlink(missing_ok=True)
            self._enabled = enabled
            self._safe_optimization = safe_optimization
            try:
                self._settings_stamp = self.state_path.stat().st_mtime_ns
            except OSError:
                self._settings_stamp = None
            if not enabled:
                self._blocked = False
                self._blocked_reason = None
                self._deferred_reason = None
            self._condition.notify_all()
        return self.snapshot()

    def _reload_settings(self):
        try:
            stamp = self.state_path.stat().st_mtime_ns
        except OSError:
            stamp = None
        if stamp == self._settings_stamp:
            return
        try:
            data = json.loads(self.state_path.read_text())
            self._enabled = data.get('enabled') is True
            self._safe_optimization = data.get('safe_optimization') is True
            self._settings_stamp = stamp
            if not self._enabled:
                self._blocked = False
                self._blocked_reason = None
                self._deferred_reason = None
        except (OSError, ValueError, TypeError):
            self._enabled = False
            self._safe_optimization = False
            self._settings_stamp = stamp

    def _sample(self, force=False):
        self._reload_settings()
        now = self.monotonic()
        if self._sample_at is not None and not force and now - self._sample_at < self.sample_interval:
            return
        try:
            raw = self.memory_reader() or {}
        except Exception:
            raw = {}
        current = {key: raw.get(key) for key in (*MEMORY_KEYS, *TREND_KEYS, *PSI_KEYS)}
        elapsed = now - self._sample_at if self._sample_at is not None else 0
        previous = self._metrics
        for counter, rate in (('pswpin_pages', 'swap_in_pages_per_sec'),
                              ('pswpout_pages', 'swap_out_pages_per_sec')):
            old, new = previous.get(counter), current.get(counter)
            current[rate] = max(0, new - old) / elapsed if elapsed > 0 and isinstance(new, int) and isinstance(old, int) and new >= old else None
        self._metrics.update(current)
        in_rate, out_rate = current['swap_in_pages_per_sec'], current['swap_out_pages_per_sec']
        if in_rate is not None or out_rate is not None:
            if max(in_rate or 0, out_rate or 0) < self.SWAP_RECOVER_PAGES_PER_SEC:
                self._quiet_swap_samples += 1
            else:
                self._quiet_swap_samples = 0
        self._sample_at = now
        try:
            own = self.process_reader() or {}
            self._own_metrics = {key: own.get(key) for key in ('process_count', 'rss_kb', 'pss_kb', 'swap_kb')}
        except Exception:
            self._own_metrics = {'process_count': 0, 'rss_kb': None, 'pss_kb': None, 'swap_kb': None}

    def _pressure(self):
        m = self._metrics
        available, total = m['ram_available_kb'], m['ram_total_kb']
        if not isinstance(available, int) or not isinstance(total, int) or total <= 0:
            return 'unavailable', ['Métricas de RAM física indisponíveis; trabalho pesado aguardando dados']
        pause = max(self.PAUSE_FLOOR_KB, int(total * (0.20 if isinstance(m['swap_total_kb'], int) else 0.25)))
        swap_total, swap_free = m['swap_total_kb'], m['swap_free_kb']
        reasons = []
        if available < pause:
            reasons.append('RAM física baixa; corte adiado e captura preservada')
        if isinstance(swap_total, int) and swap_total > 0 and isinstance(swap_free, int):
            if swap_free <= max(128_000, int(swap_total * 0.05)):
                reasons.append('Swap quase esgotada; trabalho pesado adiado')
        in_rate, out_rate = m['swap_in_pages_per_sec'], m['swap_out_pages_per_sec']
        trend_available = in_rate is not None or out_rate is not None
        if trend_available and max(in_rate or 0, out_rate or 0) >= self.SWAP_THRASH_PAGES_PER_SEC:
            reasons.append('Atividade intensa de swap; trabalho pesado adiado')
        some, full = m['psi_some_avg10'], m['psi_full_avg10']
        if (isinstance(some, (int, float)) and some >= 40) or (isinstance(full, (int, float)) and full >= 5):
            reasons.append('Pressão PSI de memória alta; trabalho pesado adiado')
        return ('high' if reasons else 'normal'), reasons

    def _can_resume(self):
        m = self._metrics
        available, total = m['ram_available_kb'], m['ram_total_kb']
        if not isinstance(available, int) or not isinstance(total, int) or total <= 0:
            return False
        swap_total, swap_free = m['swap_total_kb'], m['swap_free_kb']
        physical_resume = max(self.PAUSE_FLOOR_KB, int(total * (0.20 if isinstance(swap_total, int) else 0.25))) + self.RESUME_GAP_KB
        if available < physical_resume:
            return False
        if isinstance(swap_total, int) and swap_total > 0:
            if not isinstance(swap_free, int) or swap_free <= max(256_000, int(swap_total * .10)):
                return False
        in_rate, out_rate = m['swap_in_pages_per_sec'], m['swap_out_pages_per_sec']
        if self._blocked_reason and 'atividade intensa de swap' in self._blocked_reason.lower():
            if (in_rate is None and out_rate is None) or self._quiet_swap_samples < 2:
                return False
            if max(in_rate or 0, out_rate or 0) >= self.SWAP_RECOVER_PAGES_PER_SEC:
                return False
        some, full = m['psi_some_avg10'], m['psi_full_avg10']
        if self._blocked_reason and 'psi' in self._blocked_reason.lower():
            if (isinstance(some, (int, float)) and some >= 10) or (isinstance(full, (int, float)) and full >= 1):
                return False
        return True

    def snapshot(self):
        with self._lock:
            self._sample()
            pressure, reasons = self._pressure()
            if self._blocked and pressure != 'unavailable' and self._can_resume():
                self._blocked = False
                self._blocked_reason = None
            if self._blocked and pressure != 'unavailable':
                pressure = 'high'
                reasons = reasons or ['Aguardando recuperação da memória e da atividade de swap']
            if pressure == 'unavailable' and self._enabled:
                self._blocked = True
                self._blocked_reason = 'indisponível'
            deferred = reasons[0] if self._enabled and reasons else None
            if self._enabled and pressure == 'unavailable':
                deferred = reasons[0]
            self._deferred_reason = deferred
            return {'enabled': self._enabled, 'safe_optimization': self._safe_optimization,
                    'pressure': pressure, 'deferred_reason': deferred,
                    **self._metrics, 'own_processes': dict(self._own_metrics)}

    def admit_work(self):
        with self._condition:
            self._sample()
            if not self._enabled:
                self._blocked = False
                self._blocked_reason = None
                self._deferred_reason = None
                return True
            pressure, reasons = self._pressure()
            if pressure == 'unavailable':
                self._blocked = True
                self._blocked_reason = 'indisponível'
                self._deferred_reason = reasons[0]
                return False
            if reasons:
                self._blocked = True
                self._blocked_reason = reasons[0]
                self._deferred_reason = reasons[0]
                return False
            if self._blocked and not self._can_resume():
                self._deferred_reason = 'Aguardando recuperação da RAM física e da swap; captura continua ativa'
                return False
            self._blocked = False
            self._blocked_reason = None
            self._deferred_reason = None
            return True

    def wait_until_ready(self, cancel_event=None, timeout=None, poll_seconds=5, on_deferred=None):
        started = self.monotonic()
        while not self.admit_work():
            if on_deferred is not None:
                on_deferred(self.snapshot())
            if cancel_event is not None and cancel_event.is_set():
                return False
            elapsed = self.monotonic() - started
            if timeout is not None and elapsed >= timeout:
                return False
            delay = min(poll_seconds, max(.01, timeout - elapsed)) if timeout is not None else poll_seconds
            if cancel_event is not None:
                cancel_event.wait(delay)
            else:
                with self._condition:
                    self._condition.wait(delay)
        return cancel_event is None or not cancel_event.is_set()

    def release_idle_caches(self, cache_clear=None):
        """Collect CortaLive-owned idle caches while the caller holds its heavy-work lock."""
        with self._lock:
            if cache_clear is not None:
                cache_clear()
            gc.collect()
