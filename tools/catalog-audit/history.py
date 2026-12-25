from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from re import fullmatch

from state_files import current_file, replace_bytes

FAILURE_LIMIT = 3
REGIONAL = -1
DAY = timedelta(days=1)
FORMAT = "CYCLE1"


@dataclass
class History:
    day: date = date.min
    misses: dict[str, int] = field(default_factory=dict)
    pending: set[str] = field(default_factory=set)

    @classmethod
    def load(cls, path: Path) -> "History":
        path = current_file(path)
        if not path.exists():
            return cls()
        header, *rows = path.read_text(encoding="ascii").splitlines()
        version, stamp, count = header.split()
        if version != FORMAT or int(count) != len(rows):
            raise ValueError("invalid_history")
        records = [row.split() for row in rows]
        misses = {key: int(streak) for key, streak, _pending in records}
        pending = {key for key, _streak, flag in records if flag == "1"}
        if len(misses) != len(rows) or not all(fullmatch(r"[0-9a-f]{64} (-1|[1-3]) [01]", row) for row in rows):
            raise ValueError("invalid_history_row")
        if any(misses[key] != FAILURE_LIMIT for key in pending):
            raise ValueError("invalid_hold")
        return cls(date.fromisoformat(stamp), misses, pending)

    def save(self, path: Path) -> None:
        lines = [f"{FORMAT} {self.day.isoformat()} {len(self.misses)}"]
        lines.extend(f"{key} {count} {int(key in self.pending)}" for key, count in self.misses.items())
        replace_bytes(path, ("\n".join(lines) + "\n").encode("ascii"))

    def advance(self, today: date, failed: set[str], restricted: set[str]) -> "History":
        if today <= self.day:
            raise ValueError("duplicate_cycle")
        prior = self.misses if today - self.day == DAY else {}
        counts = {key: min(FAILURE_LIMIT, max(0, prior.get(key, 0)) + 1) for key in failed}
        counts.update(dict.fromkeys(restricted, REGIONAL))
        return History(today, counts)

    def retained(self, previous: set[str]) -> set[str]:
        return {key for key in previous if self.misses.get(key, 0) < FAILURE_LIMIT}

    def unconfirmed(self, today: date, missing: set[str]) -> set[str]:
        return missing - self.pending if today - self.day == DAY else missing
