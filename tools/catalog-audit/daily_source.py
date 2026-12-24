import json
import random
import subprocess
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from tenacity import (
    Retrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_chain,
    wait_fixed,
)

from broadcast import MAX_CATALOG, SOURCE, Broadcast, catalog_entries, render
from budget import pause, require
from media_request import retrieve
from publication import playlist_name, selection
from state_files import HISTORY, LEGACY_ENTRIES, REPORT
from storage import Storage

FEED = "source.m3u"
ORDER = "order.txt"
BASE = "base.txt"
RETRY_DELAYS = (5, 15, 30)


def download() -> bytes:
    attempts = Retrying(retry=retry_if_exception_type((ValueError, OSError, subprocess.SubprocessError)), sleep=pause,
                        wait=wait_chain(*map(wait_fixed, RETRY_DELAYS)),
                        stop=stop_after_attempt(len(RETRY_DELAYS) + 1), reraise=True)
    payload, origin = attempts(retrieve, SOURCE, MAX_CATALOG, hops=0)
    if origin != SOURCE:
        raise ValueError("unexpected_catalog")
    return payload


def base_id(directory: Path, stamp: int) -> str:
    paths = [directory / name for name in (HISTORY, REPORT, playlist_name(stamp), LEGACY_ENTRIES)]
    parts = [sha256(path.read_bytes()).hexdigest() if path.is_file() else "-" for path in paths]
    return " ".join(parts)


@dataclass(frozen=True)
class DailySource:
    journal: Path
    entries: dict[str, Broadcast]
    candidates: list[Broadcast]
    stamp: int

    @classmethod
    def pin(cls, storage: Storage, local: datetime, limit: int | None = None) -> "DailySource":
        journal = storage.root / "cycles" / local.date().isoformat()
        previous, _accepted = selection(storage.base / REPORT)
        reference = base_id(storage.base, previous)
        if not journal.exists():
            stamp = max(previous + 1, int(local.timestamp()))
            cls.capture(journal, stamp, reference, limit)
        stamp_text, *parts = (journal / BASE).read_text(encoding="ascii").split()
        payload = (journal / FEED).read_bytes()
        if " ".join(parts) != f"{reference} {sha256(payload).hexdigest()}":
            raise ValueError("cycle_base_changed")
        entries = catalog_entries(payload)
        order = (journal / ORDER).read_text(encoding="ascii").splitlines()
        if len(order) != len(entries) or set(order) != entries.keys():
            raise ValueError("invalid_cycle_order")
        return cls(journal, entries, [entries[key] for key in order], int(stamp_text))

    @staticmethod
    def capture(journal: Path, stamp: int, reference: str, limit: int | None = None) -> None:
        require()
        payload = download()
        entries = catalog_entries(payload)
        print(json.dumps({"stage": "source", "listed": payload.count(b"#EXTINF"), "usable": len(entries)}))
        order = list(entries)
        random.SystemRandom().shuffle(order)
        if limit is not None:
            order = order[:limit]
            payload = render(entries, set(order))
        staged = journal.with_name(uuid4().hex)
        staged.mkdir(mode=0o700, parents=True)
        (staged / FEED).write_bytes(payload)
        (staged / ORDER).write_text("\n".join(order), encoding="ascii")
        (staged / BASE).write_text(f"{stamp} {reference} {sha256(payload).hexdigest()}", encoding="ascii")
        staged.rename(journal)
