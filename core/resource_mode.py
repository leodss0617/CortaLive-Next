"""Opt-in resource gate for CortaLive's own heavy work."""
from __future__ import annotations
import json, os, threading, time
from pathlib import Path


def parse_meminfo(contents: str) -> dict:
    values = {}
    for line in contents.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0].rstrip(':') in ('MemTotal','MemAvailable','SwapTotal','SwapFree'):
            try: values[parts[0].rstrip(':')] = int(parts[1])
            except ValueError: pass
    return {'ram_total_kb':values.get('MemTotal'),'ram_available_kb':values.get('MemAvailable'),
            'swap_total_kb':values.get('SwapTotal'),'swap_free_kb':values.get('SwapFree')}


def read_meminfo():
    try: return parse_meminfo(Path('/proc/meminfo').read_text())
    except OSError: return parse_meminfo('')


def own_process_memory(proc_root='/proc', root_pid=None):
    """Aggregate only this process and descendants; never read process names or argv."""
    root_pid=int(root_pid or os.getpid()); parents={root_pid:None}; candidates={}
    try: entries=list(Path(proc_root).iterdir())
    except OSError: entries=[]
    for entry in entries:
        if not entry.name.isdigit(): continue
        try:
            rest=(entry/'stat').read_text().rsplit(')',1)[1].split()
            candidates[int(entry.name)]=int(rest[1])
        except (OSError,ValueError,IndexError): continue
    changed=True
    while changed:
        changed=False
        for pid,ppid in candidates.items():
            if pid not in parents and ppid in parents: parents[pid]=ppid;changed=True
    rss=pss=0
    for pid in parents:
        folder=Path(proc_root)/str(pid)
        try: pss+=int(next(x.split()[1] for x in (folder/'smaps_rollup').read_text().splitlines() if x.startswith('Pss:')))
        except (OSError,ValueError,StopIteration): pass
        try: rss+=int(next(x.split()[1] for x in (folder/'status').read_text().splitlines() if x.startswith('VmRSS:')))
        except (OSError,ValueError,StopIteration): pass
    return {'process_count':len(parents),'rss_kb':rss,'pss_kb':pss}


class ResourceMode:
    PAUSE_FLOOR_KB=1_000_000
    RESUME_GAP_KB=512_000
    def __init__(self,state_path,memory_reader=read_meminfo,process_reader=own_process_memory,monotonic=time.monotonic):
        self.state_path=Path(state_path);self.memory_reader=memory_reader;self.process_reader=process_reader;self.monotonic=monotonic
        self._lock=threading.RLock();self._condition=threading.Condition(self._lock)
        self._enabled=False;self._safe_optimization=False;self._blocked=False;self._deferred_reason=None
        try:
            data=json.loads(self.state_path.read_text());self._enabled=data.get('enabled') is True;self._safe_optimization=data.get('safe_optimization') is True
        except (OSError,ValueError,TypeError): pass
    def configure(self,enabled,safe_optimization=False):
        if not isinstance(enabled,bool) or not isinstance(safe_optimization,bool): raise ValueError('Opções inválidas')
        with self._condition:
            self.state_path.parent.mkdir(parents=True,exist_ok=True);temp=self.state_path.with_suffix('.tmp')
            try:
                temp.write_text(json.dumps({'enabled':enabled,'safe_optimization':safe_optimization}))
                try: os.chmod(temp,0o600)
                except OSError: pass
                os.replace(temp,self.state_path)
            finally:
                temp.unlink(missing_ok=True)
            self._enabled=enabled;self._safe_optimization=safe_optimization
            if not enabled: self._blocked=False;self._deferred_reason=None
            self._condition.notify_all()
        return self.snapshot()
    def _memory(self):
        try:
            values=self.memory_reader() or {}
            return {k:values.get(k) for k in ('ram_total_kb','ram_available_kb','swap_total_kb','swap_free_kb')}
        except Exception: return {k:None for k in ('ram_total_kb','ram_available_kb','swap_total_kb','swap_free_kb')}
    def snapshot(self):
        with self._lock:
            m=self._memory()
            try: own=self.process_reader()
            except Exception: own={'process_count':0,'rss_kb':None,'pss_kb':None}
            return {'enabled':self._enabled,'safe_optimization':self._safe_optimization,'deferred_reason':self._deferred_reason,
                    **m,'own_processes':own}
    def admit_work(self):
        with self._condition:
            if not self._enabled: self._blocked=False;self._deferred_reason=None;return True
            m=self._memory();available,total=m['ram_available_kb'],m['ram_total_kb']
            if available is None or total is None: self._deferred_reason=None;return True
            pause=max(self.PAUSE_FLOOR_KB,int(total*.20));resume=pause+self.RESUME_GAP_KB
            if self._blocked:
                if available<resume: self._deferred_reason='Aguardando RAM física disponível; captura continua ativa';return False
                self._blocked=False
            elif available<pause:
                self._blocked=True;self._deferred_reason='RAM física baixa; corte adiado e captura preservada';return False
            self._deferred_reason=None;return True
    def wait_until_ready(self,cancel_event=None,timeout=None,poll_seconds=5):
        started=self.monotonic()
        while not self.admit_work():
            if cancel_event is not None and cancel_event.is_set(): return False
            elapsed=self.monotonic()-started
            if timeout is not None and elapsed>=timeout: return False
            delay=min(poll_seconds,max(.01,timeout-elapsed)) if timeout is not None else poll_seconds
            if cancel_event is not None: cancel_event.wait(delay)
            else:
                with self._condition: self._condition.wait(delay)
        return cancel_event is None or not cancel_event.is_set()
