"""In-memory limit on failed logins, per client IP and per email.

Per-process only: with several workers each one counts separately, which
still slows guessing down. Swap for Redis if the API is scaled out.
"""

import threading
import time
from collections import defaultdict, deque


class FailedAttemptLimiter:
    def __init__(self, max_failures, window_seconds):
        self.max_failures = max_failures
        self.window_seconds = window_seconds
        self._failures = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, key, now):
        attempts = self._failures[key]
        while attempts and now - attempts[0] > self.window_seconds:
            attempts.popleft()
        if not attempts:
            self._failures.pop(key, None)
        return attempts

    def retry_after(self, *keys):
        """Seconds to wait if any key is locked out, else 0."""
        now = time.monotonic()
        wait = 0
        with self._lock:
            for key in keys:
                attempts = self._prune(key, now)
                if len(attempts) >= self.max_failures:
                    wait = max(wait, int(self.window_seconds - (now - attempts[0])) + 1)
        return wait

    def record_failure(self, *keys):
        now = time.monotonic()
        with self._lock:
            for key in keys:
                self._failures[key].append(now)

    def reset(self, *keys):
        with self._lock:
            for key in keys:
                self._failures.pop(key, None)


# 10 failures within 15 minutes locks that IP or email out for the rest of the window.
login_limiter = FailedAttemptLimiter(max_failures=10, window_seconds=15 * 60)
# At most 20 emailed codes (sign-up, sign-in, reset) per IP per hour.
code_send_limiter = FailedAttemptLimiter(max_failures=20, window_seconds=60 * 60)
