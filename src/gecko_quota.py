"""Coordinate GeckoTerminal public quota across STAMP processes."""
import contextlib
import email.utils
import fcntl
import json
import math
import os
import pathlib
import time
import tempfile
import stat
from urllib.error import HTTPError

# Provider documentation: approximately 10 requests/minute, variable.
SPACING = 8.0
DEFAULT_COOLDOWN = 60.0

class RateDeferred(OSError):
    """Provider cooldown exceeds the caller's wait budget."""

def state_directory():
    default = pathlib.Path(tempfile.gettempdir()) / ("stamp-gecko-quota-" + str(os.getuid()))
    path = pathlib.Path(os.environ.get("STAMP_GECKO_STATE_DIR", str(default)))
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise RateDeferred("GeckoTerminal quota directory must be private and owned by service account")
    return path

def retry_after_seconds(headers, now):
    value = (headers.get("Retry-After", "") if headers else "").strip()
    if value.isdigit():
        return int(value)
    if value:
        try:
            return max(0.0, email.utils.parsedate_to_datetime(value).timestamp() - now)
        except (ValueError, TypeError, OverflowError):
            pass
    return DEFAULT_COOLDOWN

@contextlib.contextmanager
def locked_state(path):
    # Separate lock inode permits atomic replacement of persisted state.
    with (path / "quota.lock").open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = path / "quota.json"
        try:
            until = float(json.loads(state.read_text())["until"]) if state.exists() else 0.0
            if not math.isfinite(until) or until < 0:
                raise ValueError("invalid_quota_state")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise RateDeferred("GeckoTerminal quota state invalid; defer request") from exc
        def set_until(value):
            tmp = state.with_suffix(".tmp")
            tmp.write_text(json.dumps({"until": value}))
            os.replace(tmp, state)
        yield until, set_until

def gecko_request(operation, wait_budget=45.0):
    path = state_directory()
    deadline = time.monotonic() + wait_budget
    while True:
        with locked_state(path) as (until, set_until):
            now = time.time()
            delay = max(0.0, until - now)
            if delay <= 0:
                # Record quota before issuing network request; keep lock until
                # any resulting 429 is persisted so no sibling bypasses it.
                set_until(now + SPACING)
                try:
                    return operation()
                except HTTPError as exc:
                    if exc.code == 429:
                        stamp = time.time()
                        set_until(max(now + SPACING, stamp + max(SPACING, retry_after_seconds(exc.headers, stamp))))
                    raise
        if time.monotonic() + delay > deadline:
            raise RateDeferred("GeckoTerminal cooldown active; request deferred")
        time.sleep(delay)
