import fcntl
import os
import random
import subprocess
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from broadcast import SOURCE, Broadcast, broadcasts
from delivery import deliver, receipt
from history import History
from live_check import WORKERS
from media_request import retrieve
from publication import active, blocked, publish
from validation import Validation

LOCAL_TIME = ZoneInfo("America/Guayaquil")
DAILY_HOUR = 19
HISTORY = Path("history.tsv")
MAX_CATALOG = 16 * 1024 * 1024
REPORT = Path("verified.txt")
SENT = Path("delivered.txt")
STATE = Path("status.txt")


def status(message: str) -> None:
    stamp = datetime.now(UTC).isoformat(timespec="seconds")
    STATE.write_text(f"{stamp} {message}\n", encoding="utf-8")


def due(now: datetime, last: date) -> bool:
    local = now.astimezone(LOCAL_TIME)
    return local.hour >= DAILY_HOUR and local.date() > last


def select(cycle: date, prior: History, scan: Validation, verified: set[str]) -> None:
    previous = scan.previous
    failed = previous - verified
    history = prior.advance(cycle, failed, scan.restricted)
    selected = verified | history.retained(previous)
    missing = previous - selected
    confirmed = prior.confirms(cycle, missing)
    held = bool(selected - scan.readings.keys()) or blocked(previous, selected, confirmed)
    if held:
        history.pending = missing
    else:
        publish(REPORT, selected, confirmed)
    history.save(HISTORY)
    count = len(previous) if held else len(selected)
    status(f"verified {len(verified)} selected {count} held {held} restricted {len(scan.restricted)}")


def catalog() -> list[Broadcast]:
    payload, origin = retrieve(SOURCE, MAX_CATALOG, hops=0)
    if origin != SOURCE:
        raise ValueError("unexpected_catalog")
    candidates = broadcasts(payload.decode("utf-8-sig"))
    if not candidates:
        raise ValueError("empty_catalog")
    random.SystemRandom().shuffle(candidates)
    return candidates


def validate(workers: int = WORKERS) -> None:
    cycle = datetime.now(LOCAL_TIME).date()
    prior = History.load(HISTORY)
    if cycle <= prior.day:
        return
    candidates = catalog()
    scan = Validation(workers, active(REPORT))
    status(f"validating {len(candidates)}")
    verified = scan.verify(candidates)
    select(cycle, prior, scan, verified)


def update(adb: str, serial: str) -> None:
    if due(datetime.now(UTC), History.load(HISTORY).day):
        validate()
    if not REPORT.exists():
        return
    version = REPORT.read_text().splitlines()[0]
    confirmation = receipt(serial, version)
    if SENT.exists() and SENT.read_text() == confirmation:
        return
    if not deliver(adb, serial, REPORT):
        status("waiting_for_device")
        return
    SENT.write_text(confirmation)
    status(f"delivered {version}")


if __name__ == "__main__":
    os.umask(0o077)
    with Path("maintenance.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            update(sys.argv[1], sys.argv[2])
        except (OSError, subprocess.SubprocessError, ValueError, RuntimeError) as failure:
            status(f"retained_previous {type(failure).__name__}")
            sys.exit(1)
