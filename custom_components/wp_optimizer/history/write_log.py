"""The write log: every value HeishaOpt sent to the heat pump (or, in shadow, would have sent), every pause for a change
by someone else and every start or switch of the steering, with the second it happened and the steering's reason, kept
for 7 days in its own store file. The panel's *Diagnostics for an issue* download carries it (ha/diagnostics_export.py):
the panel's own action list keeps only the last 30 in memory and a reload clears it, so a burst of writes could not be
dated to the second afterwards (20 Dec 2026, a 5H: ten water targets in three minutes after two reloads)."""
from __future__ import annotations

from ..config import CFG
from ..models.rounding import rnd

_C = CFG["write_log"]
KEEP_S = _C["keep_d"] * 86400   # s: entries older than this are dropped
MAX_ENTRIES = _C["max_entries"]   # at most this many (a write every 30 s for a week stays under it)
SAVE_S = _C["save_s"]       # s: the store is written at most this often (and when HeishaOpt stops)
REASON_MAX = _C["reason_max"]   # characters of the steering's reason kept per entry


class WriteLog:
    """Entries [ts, item, action, value, dry, reason], oldest first."""

    def __init__(self) -> None:
        self.entries: list[list] = []

    def add(self, ts: float, item: str, action: str, value=None, dry: bool = False, reason: str | None = None) -> None:
        if value is not None and not isinstance(value, (int, float, str, bool)):
            value = str(value)
        r = None if not reason else str(reason)[:REASON_MAX]
        self.entries.append([rnd(float(ts), "duration"), str(item), str(action), value, bool(dry), r])
        if len(self.entries) > MAX_ENTRIES + 500:      # trimmed in batches, not on every entry
            del self.entries[:len(self.entries) - MAX_ENTRIES]

    def prune(self, now: float) -> None:
        cut = now - KEEP_S
        i = 0
        while i < len(self.entries) and self.entries[i][0] < cut:
            i += 1
        if i:
            del self.entries[:i]
        if len(self.entries) > MAX_ENTRIES:
            del self.entries[:len(self.entries) - MAX_ENTRIES]

    def since(self, start: float) -> list[dict]:
        return [{"ts": e[0], "item": e[1], "action": e[2], "value": e[3], "dry_run": e[4], "reason": e[5]}
                for e in self.entries if e[0] >= start]

    def to_list(self) -> list[list]:
        return [list(e) for e in self.entries]

    def load(self, data, now: float | None = None) -> None:
        """From the store; malformed entries are skipped."""
        out = []
        for e in data if isinstance(data, list) else []:
            if isinstance(e, (list, tuple)) and len(e) == 6 and isinstance(e[0], (int, float)):
                out.append([float(e[0]), str(e[1]), str(e[2]), e[3], bool(e[4]),
                            e[5] if isinstance(e[5], str) else None])
        out.sort(key=lambda e: e[0])
        self.entries = out
        if now is not None:
            self.prune(now)
