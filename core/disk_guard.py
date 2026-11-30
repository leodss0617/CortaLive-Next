"""Optional low-disk guard for installations with a configured reserve."""
import math
import shutil
from pathlib import Path


def minimum_free_gb_from_environment(value):
    """Parse the reserve used by the engine, failing closed for bad configuration."""
    if value in (None, ""):
        return 0
    try:
        reserve = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("CORTALIVE_MIN_FREE_GB must be numeric") from exc
    if not math.isfinite(reserve) or reserve < 0:
        raise ValueError("CORTALIVE_MIN_FREE_GB must be finite and non-negative")
    return reserve


def minimum_free_space_available(path, minimum_free_gb=0):
    """Return whether a path's filesystem retains its configured free-space reserve."""
    try:
        reserve = float(minimum_free_gb)
    except (TypeError, ValueError):
        raise ValueError("minimum_free_gb must be numeric")
    if not math.isfinite(reserve) or reserve < 0:
        raise ValueError("minimum_free_gb must be finite and non-negative")
    if reserve == 0:
        return True
    return shutil.disk_usage(Path(path)).free >= int(reserve * 1024**3)
