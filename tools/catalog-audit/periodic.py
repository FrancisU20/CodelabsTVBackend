import os
import subprocess
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from budget import BudgetExpired, require
from daily_source import DailySource
from decision import Decision
from delivery import deliver, receipt
from failure import code
from history import History
from media_request import WORKERS
from publication import active, playlist_name, publish, selection
from state_files import HISTORY, LEGACY_ENTRIES, REPORT, WriterBusy, replace_bytes
from storage import Storage
from validation import Validation

LOCAL_TIME = ZoneInfo("America/Guayaquil")
DAILY_HOUR = 20
SENT = Path("delivered.txt")
STATE = Path("status.txt")
PENDING = "pending"
COMPLETE = "complete"


def status(message: str, root: Path) -> None:
    stamp = datetime.now(UTC).isoformat(timespec="seconds")
    replace_bytes(root / STATE.name, f"{stamp} {message}\n".encode())


def due(now: datetime, last: date) -> bool:
    local = now.astimezone(LOCAL_TIME)
    return local.hour >= DAILY_HOUR and local.date() > last


def commit(storage: Storage, decision: Decision, previous: set[str], source: DailySource | None) -> None:
    base = storage.base
    version = storage.version()
    snapshot = decision.snapshot(base, source)
    if decision.held:
        decision.history.pending = previous - decision.selected
        if previous and (base / REPORT.name).is_file():
            (version / REPORT.name).write_bytes((base / REPORT.name).read_bytes())
    else:
        publish(version / REPORT.name, decision.selected, decision.confirmed, source.stamp if source else None)
    if decision.legacy_entries:
        (version / LEGACY_ENTRIES).write_bytes(decision.legacy_entries)
    if snapshot:
        stamp, _accepted = selection(version / REPORT.name)
        (version / playlist_name(stamp)).write_bytes(snapshot)
    storage.commit(version, decision.history)


def select(cycle: date, prior: History, scan: Validation, verified: set[str]) -> None:
    storage = local_storage()
    with storage.writer():
        if History.load(storage.base / HISTORY.name).day >= cycle or active(storage.base / REPORT.name) != scan.previous:
            return
        decision = Decision.resolve(cycle, prior, scan, verified)
        decision.held |= not decision.selected.issubset(scan.previous & scan.readings.keys())
        commit(storage, decision, scan.previous, None)


def process(storage: Storage, local: datetime, prior: History, workers: int) -> None:
    source = DailySource.pin(storage, local)
    scan = Validation(workers, active(storage.base / REPORT.name), journal=source.journal)
    status(f"validating {len(source.candidates)}", storage.root)
    verified = scan.verify(source.candidates)
    require()
    decision = Decision.resolve(local.date(), prior, scan, verified)
    commit(storage, decision, scan.previous, source)
    count = len(scan.previous) if decision.held else len(decision.selected)
    status(f"verified {len(verified)} selected {count} held {decision.held} restricted {len(scan.restricted)}", storage.root)


def run(storage: Storage, local: datetime, workers: int = WORKERS, scheduled: bool = True) -> str:
    try:
        require()
        local = local.astimezone(LOCAL_TIME)
        with storage.writer():
            prior = History.load(storage.base / HISTORY.name)
            ready = due(local, prior.day) if scheduled else local.date() > prior.day
            if ready:
                process(storage, local, prior, workers)
            require()
            storage.distribute()
            return COMPLETE
    except (BudgetExpired, WriterBusy):
        return PENDING


def local_storage() -> Storage:
    return Storage(REPORT.parent, REPORT.parent / "public")


def validate(workers: int = WORKERS) -> None:
    run(local_storage(), datetime.now(LOCAL_TIME), workers, scheduled=False)


def update(adb: str | None = None, serial: str | None = None) -> str:
    storage = local_storage()
    outcome = run(storage, datetime.now(LOCAL_TIME))
    if not adb or not serial or outcome == PENDING:
        return outcome
    with storage.writer():
        report = storage.base / REPORT.name
        if not report.exists():
            return outcome
        version = report.read_text(encoding="ascii").splitlines()[0]
        confirmation = receipt(serial, version).encode()
        sent = storage.root / SENT
        if not deliver(adb, serial, report, sent.exists() and sent.read_bytes() == confirmation):
            status("waiting_for_device", storage.root)
            return PENDING
        replace_bytes(sent, confirmation)
        status(f"delivered {version}", storage.root)
    return outcome


if __name__ == "__main__":
    os.umask(0o077)
    if len(sys.argv) not in (1, 3):
        sys.exit("Uso: periodic.py [adb serial]")
    try:
        if update(*sys.argv[1:]) == PENDING:
            sys.exit(os.EX_TEMPFAIL)
    except (OSError, subprocess.SubprocessError, ValueError, RuntimeError) as failure:
        status(f"failed {code(failure)}", REPORT.parent)
        sys.exit(1)
