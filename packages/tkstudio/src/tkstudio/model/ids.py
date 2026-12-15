"""ULID generation and validation for widget uids.

A ULID is 26 Crockford base32 characters: 48 bits of millisecond timestamp
followed by 80 bits of randomness. ULIDs sort by creation time, which keeps
JSON diffs stable and readable. Generation is monotonic within one process:
two ids made in the same millisecond still sort in creation order.
"""

from __future__ import annotations

import os
import re
import threading
import time

__all__ = ["is_uid", "new_uid", "uid_timestamp_ms"]

_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_DECODE = {c: i for i, c in enumerate(_ALPHABET)}
_UID_RE = re.compile(r"^[0-7][0-9A-HJKMNP-TV-Z]{25}$")
_RANDOM_MAX = (1 << 80) - 1

_lock = threading.Lock()
_last_ms = -1
_last_rand = 0


def _encode(value: int, length: int) -> str:
    chars = []
    for _ in range(length):
        chars.append(_ALPHABET[value & 0x1F])
        value >>= 5
    return "".join(reversed(chars))


def new_uid() -> str:
    """Return a new monotonic ULID string."""
    global _last_ms, _last_rand
    with _lock:
        ms = time.time_ns() // 1_000_000
        if ms <= _last_ms:
            # Same (or earlier, clock moved back) millisecond: increment randomness.
            ms = _last_ms
            rand = _last_rand + 1
            if rand > _RANDOM_MAX:  # pragma: no cover - 2**80 ids in one ms
                ms += 1
                rand = int.from_bytes(os.urandom(10), "big")
        else:
            rand = int.from_bytes(os.urandom(10), "big")
        _last_ms, _last_rand = ms, rand
    return _encode(ms, 10) + _encode(rand, 16)


def is_uid(value: object) -> bool:
    """True if ``value`` is a syntactically valid ULID string."""
    return isinstance(value, str) and bool(_UID_RE.match(value))


def uid_timestamp_ms(uid: str) -> int:
    """Return the millisecond timestamp encoded in ``uid``."""
    if not is_uid(uid):
        raise ValueError(f"not a valid uid: {uid!r}")
    value = 0
    for ch in uid[:10]:
        value = (value << 5) | _DECODE[ch]
    return value
