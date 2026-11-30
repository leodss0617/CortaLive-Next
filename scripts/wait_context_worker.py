#!/usr/bin/env python3
"""Wait until the stopped publisher context worker releases its exclusive lock."""
import fcntl
import sys
import time
from pathlib import Path

root=Path(sys.argv[1])
lock=root/"context-worker.lock"
if lock.exists():
    with lock.open("a") as stream:
        deadline=time.monotonic()+90
        while True:
            try:
                fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic()>=deadline:
                    raise SystemExit("BLOQUEADO: worker contextual não encerrou.")
                time.sleep(1)
print("WORKER_IDLE")
