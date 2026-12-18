"""Bounded, credential-redacting log collection for sandboxed executions."""

from __future__ import annotations

import re
from typing import Any

_CREDENTIAL_PATTERNS = (
    re.compile(r"(?i)(api[_-]?key|secret|password|token|authorization)\s*[:=]\s*[^\s,;\"']+"),
    re.compile(r"postgresql(?:\+\w+)?://[^\s\"']+"),
    re.compile(r"redis://[^\s\"']+"),
    re.compile(r"AIza[0-9A-Za-z\-_]{20,}"),
    re.compile(r"(?:sk|tvly|ghp|xoxb)-[A-Za-z0-9\-_]{10,}"),
)
_WINDOWS_PATH_RE = re.compile(r"[A-Za-z]:\\(?:[^\\\r\n\"']+[\\/]?)+")
_UNIX_HOST_PATH_RE = re.compile(r"/(?:home|Users|var|etc|root|opt)/[^\s\"']+")


def redact_sensitive_text(text: str, *, extra_sensitive_values: list[str] | None = None) -> tuple[str, bool]:
    """Redact host filesystem paths, credentials, and URL secrets from execution logs."""
    cleaned = str(text or "")
    redacted = False

    for secret in extra_sensitive_values or []:
        if secret and len(secret) >= 4 and secret in cleaned:
            cleaned = cleaned.replace(secret, "[REDACTED]")
            redacted = True

    for pattern in _CREDENTIAL_PATTERNS:
        new_text, count = pattern.subn("[REDACTED_CREDENTIAL]", cleaned)
        if count:
            cleaned = new_text
            redacted = True

    new_win, count_win = _WINDOWS_PATH_RE.subn("[HOST_PATH]", cleaned)
    if count_win:
        cleaned = new_win
        redacted = True

    new_unix, count_unix = _UNIX_HOST_PATH_RE.subn("[HOST_PATH]", cleaned)
    if count_unix:
        cleaned = new_unix
        redacted = True

    return cleaned, redacted


class BoundedLogCollector:
    """Accumulates stream-tagged log chunks within a strict total byte ceiling."""

    def __init__(self, *, max_bytes: int = 512 * 1024, extra_sensitive_values: list[str] | None = None) -> None:
        self.max_bytes = max(4096, int(max_bytes))
        self.extra_sensitive_values = list(extra_sensitive_values or [])
        self.used_bytes = 0
        self.truncated = False
        self.entries: list[dict[str, Any]] = []

    def append(self, stream: str, raw_text: str) -> dict[str, Any] | None:
        if not raw_text:
            return None
        if self.used_bytes >= self.max_bytes:
            self.truncated = True
            return None

        cleaned, was_redacted = redact_sensitive_text(raw_text, extra_sensitive_values=self.extra_sensitive_values)
        encoded = cleaned.encode("utf-8", errors="replace")
        remaining = self.max_bytes - self.used_bytes

        if len(encoded) > remaining:
            notice = "\n...[LOG TRUNCATED AT CONFIGURED LIMIT]"
            keep = max(0, remaining - len(notice.encode("utf-8")))
            cleaned = encoded[:keep].decode("utf-8", errors="ignore") + notice
            self.used_bytes = self.max_bytes
            self.truncated = True
        else:
            self.used_bytes += len(encoded)

        entry = {
            "seq": len(self.entries) + 1,
            "stream": stream if stream in {"stdout", "stderr", "env_prep", "system"} else "system",
            "content": cleaned,
            "redacted": was_redacted,
        }
        self.entries.append(entry)
        return entry
