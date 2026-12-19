"""Replay-resistant webhook intake: refuse a delivery seen before, or one sent too long ago.

A valid signature proves who sent a delivery, not that it is the first time it arrives. Anyone who
captured one signed request (a log, a proxy, a retry queue) can send it again, and the receiver runs
its action again. `ReplayGuard` is checked after the signature and before the action:

- a delivery with no id, or no timestamp when one is required, is refused;
- a timestamp older than the freshness window, or further ahead than it, is refused;
- an id already accepted inside the window is refused;
- ids are remembered only for the window (a replay older than that is stale anyway), and at most
  `max_ids` of them: when that many fresh ids are held, a new delivery is refused rather than one
  forgotten, so a flood can delay deliveries but never reopen a replay.

The timestamp must be one the signature covers (the provider's signed timestamp header), or a
replayer simply sends a new one. Ids live in memory: a restart forgets them, and the freshness
window is what still bounds a replay across one. Each refusal has its own reason. Reference:
docs/security-ratchet.md ("Safe remote control").

Vendor-verbatim: adopters copy this file byte-identical into their own `src/` (manifest key
`webhook_replay`). Stdlib only, Python 3.9+.
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass

DEFAULT_WINDOW_S = 300.0
DEFAULT_MAX_IDS = 10_000
MAX_ID_LENGTH = 200

ACCEPTED = "accepted"
REPLAYED = "replayed"
STALE = "stale"
FROM_FUTURE = "from_future"
NO_ID = "no_id"
NO_TIMESTAMP = "no_timestamp"
STORE_FULL = "store_full"


@dataclass(frozen=True)
class Verdict:
    """`ok` is True only for `reason == ACCEPTED`; every refusal names its own reason."""

    ok: bool
    reason: str


class ReplayGuard:
    """Seen delivery ids plus a freshness window; thread-safe, one per webhook source."""

    def __init__(
        self,
        *,
        window_s: float = DEFAULT_WINDOW_S,
        max_ids: int = DEFAULT_MAX_IDS,
        require_timestamp: bool = True,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if window_s <= 0 or max_ids <= 0:
            raise ValueError("window_s and max_ids must be positive")
        self._window = window_s
        self._max_ids = max_ids
        self._require_timestamp = require_timestamp
        self._clock = clock
        self._seen: OrderedDict[str, float] = OrderedDict()  # id -> when it was accepted, oldest first
        self._lock = threading.Lock()

    def check(self, delivery_id: str | None, sent_at: float | None = None) -> Verdict:
        """Accept and remember `delivery_id` once, or refuse it; `sent_at` is the signed send time, epoch seconds."""
        if not delivery_id or len(delivery_id) > MAX_ID_LENGTH:
            return Verdict(False, NO_ID)
        now = self._clock()
        if sent_at is None:
            if self._require_timestamp:
                return Verdict(False, NO_TIMESTAMP)
        elif now - sent_at > self._window:
            return Verdict(False, STALE)
        elif sent_at - now > self._window:
            return Verdict(False, FROM_FUTURE)
        with self._lock:
            self._forget_before(now - self._window)
            if delivery_id in self._seen:
                return Verdict(False, REPLAYED)
            if len(self._seen) >= self._max_ids:
                return Verdict(False, STORE_FULL)
            self._seen[delivery_id] = now
        return Verdict(True, ACCEPTED)

    def _forget_before(self, cutoff: float) -> None:
        while self._seen:
            oldest_id, accepted_at = next(iter(self._seen.items()))
            if accepted_at >= cutoff:
                return
            del self._seen[oldest_id]
