"""In-memory login rate limiter. Note: state is per-process, not shared
across instances - a real multi-instance deployment would need this
backed by Redis or a DB table instead."""
import time
from collections import defaultdict
from threading import Lock

MAX_FAILED_ATTEMPTS = 5
LOCKOUT_SECONDS = 60

_failed_attempts = defaultdict(list)
_state_lock = Lock()


def is_locked_out(username: str) -> bool:
    now = time.time()
    with _state_lock:
        recent = [t for t in _failed_attempts.get(username, []) if now - t < LOCKOUT_SECONDS]
        _failed_attempts[username] = recent
        return len(recent) >= MAX_FAILED_ATTEMPTS


def record_failed_attempt(username: str) -> None:
    with _state_lock:
        _failed_attempts[username].append(time.time())


def reset_attempts(username: str) -> None:
    with _state_lock:
        _failed_attempts.pop(username, None)


def _reset_all_state_for_tests() -> None:
    """Clears rate limit state between tests."""
    with _state_lock:
        _failed_attempts.clear()
