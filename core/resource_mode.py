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
CGROUP_MEMORY_KEYS = ('cgroup_memory_limit_kb', 'cgroup_memory_available_kb',
                      'cgroup_swap_limit_kb', 'cgroup_swap_free_kb')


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


def read_meminfo(proc_root='/proc'):
    return _read_optional(Path(proc_root)/'meminfo', parse_meminfo)


def _cgroup_value(path):
    try:
        value=Path(path).read_text().strip()
        if value.isdigit():return int(value)
    except (OSError,ValueError):
        pass
    return None


def _unescape_mount_field(value):
    return value.replace('\\040',' ').replace('\\011','\t').replace('\\012','\n').replace('\\134','\\')


def read_cgroup_v2_memory(proc_root='/proc', cgroup_root='/sys/fs/cgroup'):
    """Return the tightest finite cgroup v2 memory and swap budget for this process."""
    proc_root=Path(proc_root)
    try:
        membership=next(line.split(':',2)[2] for line in (proc_root/'self'/'cgroup').read_text().splitlines()
                        if line.startswith('0::'))
        root=Path(cgroup_root).resolve();mount_root='/'
        try:mountinfo=(proc_root/'self'/'mountinfo').read_text().splitlines()
        except OSError:mountinfo=[]
        for line in mountinfo:
            before,separator,after=line.partition(' - ')
            if not separator:continue
            fields=before.split();filesystem=after.split()
            if len(fields)<5 or not filesystem or filesystem[0]!='cgroup2':continue
            mount_root=_unescape_mount_field(fields[3])
            root=Path(_unescape_mount_field(fields[4])).resolve()
            break
        member=_unescape_mount_field(membership)
        if mount_root!='/' and member!=mount_root and not member.startswith(mount_root.rstrip('/')+'/'):
            return {}
        suffix=member[len(mount_root.rstrip('/')):] if mount_root!='/' else member
        relative=Path(suffix.lstrip('/'))
        if '..' in relative.parts:return {}
        folder=(root/relative).resolve()
        if not folder.is_relative_to(root):return {}
    except (OSError,StopIteration,ValueError):
        return {}
    chain=[];current=folder
    while current.is_relative_to(root):
        chain.append(current)
        if current==root:break
        current=current.parent
    result={}
    for limit_name,current_name,out_limit,out_available in (
        ('memory.max','memory.current','cgroup_memory_limit_kb','cgroup_memory_available_kb'),
        ('memory.swap.max','memory.swap.current','cgroup_swap_limit_kb','cgroup_swap_free_kb')):
        budgets=[]
        for item in chain:
            limit=_cgroup_value(item/limit_name);used=_cgroup_value(item/current_name)
            if limit is not None and used is not None and limit>0:
                budgets.append((limit,max(0,limit-used)))
        if budgets:
            result[out_limit]=min(item[0] for item in budgets)//1024
            result[out_available]=min(item[1] for item in budgets)//1024
    return result


def read_memory_telemetry(proc_root='/proc', cgroup_root='/sys/fs/cgroup'):
    proc_root=Path(proc_root)
    values=read_meminfo(proc_root)
    values.update(_read_optional(proc_root/'vmstat',parse_vmstat))
    values.update(_read_optional(proc_root/'pressure'/'memory',parse_pressure))
    values.update(read_cgroup_v2_memory(proc_root,cgroup_root))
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
        self._metrics = {key: None for key in (*MEMORY_KEYS, *CGROUP_MEMORY_KEYS, *TREND_KEYS, *PSI_KEYS,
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
        current = {key: raw.get(key) for key in (*MEMORY_KEYS, *CGROUP_MEMORY_KEYS, *TREND_KEYS, *PSI_KEYS)}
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
        host_available,host_total=m['ram_available_kb'],m['ram_total_kb']
        cgroup_available,cgroup_total=m['cgroup_memory_available_kb'],m['cgroup_memory_limit_kb']
        available=min(x for x in (host_available,cgroup_available) if isinstance(x,int)) if any(isinstance(x,int) for x in (host_available,cgroup_available)) else None
        total=min(x for x in (host_total,cgroup_total) if isinstance(x,int)) if any(isinstance(x,int) for x in (host_total,cgroup_total)) else None
        if not isinstance(available,int) or not isinstance(total,int) or total<=0:
            return 'unavailable', ['Métricas de RAM disponíveis no host/cgroup indisponíveis; trabalho pesado aguardando dados']
        has_swap=isinstance(m['swap_total_kb'],int) or isinstance(m['cgroup_swap_limit_kb'],int)
        pause=max(self.PAUSE_FLOOR_KB,int(total*(0.20 if has_swap else 0.25)))
        host_swap_total,host_swap_free=m['swap_total_kb'],m['swap_free_kb']
        cgroup_swap_total,cgroup_swap_free=m['cgroup_swap_limit_kb'],m['cgroup_swap_free_kb']
        swap_total=min(x for x in (host_swap_total,cgroup_swap_total) if isinstance(x,int)) if any(isinstance(x,int) for x in (host_swap_total,cgroup_swap_total)) else None
        swap_free=min(x for x in (host_swap_free,cgroup_swap_free) if isinstance(x,int)) if any(isinstance(x,int) for x in (host_swap_free,cgroup_swap_free)) else None
        reasons = []
        if available < pause:
            if isinstance(cgroup_available,int) and cgroup_available<=(host_available if isinstance(host_available,int) else cgroup_available):
                reasons.append('Limite de memória do cgroup baixo; corte adiado e captura preservada')
            else:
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
        host_available,host_total=m['ram_available_kb'],m['ram_total_kb']
        cg_available,cg_total=m['cgroup_memory_available_kb'],m['cgroup_memory_limit_kb']
        available=min(x for x in (host_available,cg_available) if isinstance(x,int)) if any(isinstance(x,int) for x in (host_available,cg_available)) else None
        total=min(x for x in (host_total,cg_total) if isinstance(x,int)) if any(isinstance(x,int) for x in (host_total,cg_total)) else None
        if not isinstance(available,int) or not isinstance(total,int) or total<=0:
            return False
        host_swap_total,host_swap_free=m['swap_total_kb'],m['swap_free_kb']
        cg_swap_total,cg_swap_free=m['cgroup_swap_limit_kb'],m['cgroup_swap_free_kb']
        swap_total=min(x for x in (host_swap_total,cg_swap_total) if isinstance(x,int)) if any(isinstance(x,int) for x in (host_swap_total,cg_swap_total)) else None
        swap_free=min(x for x in (host_swap_free,cg_swap_free) if isinstance(x,int)) if any(isinstance(x,int) for x in (host_swap_free,cg_swap_free)) else None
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

    def wait_until_ready(self, cancel_event=None, timeout=30.0, poll_seconds=5, on_deferred=None):
        started = self.monotonic()
        timeout = 30.0 if timeout is None else max(0.0,float(timeout))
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
