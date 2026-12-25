from dataclasses import dataclass
from datetime import date
from pathlib import Path

from broadcast import catalog_entries, render
from daily_source import DailySource
from history import History
from publication import blocked, playlist_name, selection
from state_files import LEGACY_ENTRIES, REPORT
from validation import Validation


@dataclass
class Decision:
    history: History
    selected: set[str]
    held: bool
    confirmed: bool
    legacy_entries: bytes | None = None

    @classmethod
    def resolve(cls, cycle: date, prior: History, scan: Validation, verified: set[str]) -> "Decision":
        previous = scan.previous
        history = prior.advance(cycle, previous - verified, scan.restricted)
        selected = verified | history.retained(previous)
        missing = previous - selected
        confirmed = not blocked(previous, previous - prior.unconfirmed(cycle, missing), False)
        return cls(history, selected, blocked(previous, selected, confirmed), confirmed)

    def snapshot(self, base: Path, source: DailySource | None) -> bytes | None:
        stamp, previous = selection(base / REPORT)
        playlist = base / playlist_name(stamp)
        if playlist.exists():
            prior = catalog_entries(playlist.read_bytes())
            if prior.keys() != previous:
                raise ValueError("inconsistent_base")
        else:
            partial = base / LEGACY_ENTRIES
            prior = catalog_entries(partial.read_bytes()) if partial.exists() else {}
            if not previous.issuperset(prior):
                raise ValueError("inconsistent_legacy_entries")
        if not source and not prior:
            return None
        latest = source.entries if source else {}
        entries = latest | {key: entry for key, entry in prior.items() if key not in latest}
        self.held |= not self.selected.issubset(entries)
        if not self.held:
            return render(entries, self.selected)
        if playlist.exists():
            return playlist.read_bytes()
        matching = previous.intersection(entries)
        if matching:
            self.legacy_entries = render(entries, matching)
        return None
