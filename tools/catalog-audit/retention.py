import re
from datetime import date, timedelta
from pathlib import Path
from shutil import rmtree

from history import History
from publication import PUBLIC_REPORT, playlist_name, selection
from state_files import HISTORY, VERSIONS
from storage import Storage

WINDOW = timedelta(days=30)
CYCLE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
VERSION = re.compile(r"[a-f0-9]{32}")
SNAPSHOT = re.compile(r"liquid-[0-9]+\.m3u")


def modified(path: Path) -> date:
    return date.fromtimestamp(path.stat().st_mtime)


def abandoned(path: Path, deadline: date) -> bool:
    return VERSION.fullmatch(path.name) is not None and not (path / HISTORY).is_file() and modified(path) < deadline


def expire(storage: Storage, day: date) -> None:
    active = storage.base
    deadline = day - WINDOW
    cycles = [path for path in (storage.root / "cycles").iterdir()
              if abandoned(path, deadline) or CYCLE.fullmatch(path.name) and path.name < deadline.isoformat()]
    versions = [path for path in (storage.root / VERSIONS).iterdir()
                if path != active and (abandoned(path, deadline) or VERSION.fullmatch(path.name)
                                       and (path / HISTORY).is_file() and History.load(path / HISTORY).day < deadline)]
    current = playlist_name(selection(storage.public / PUBLIC_REPORT)[0])
    obsolete = [path for path in storage.public.glob("liquid-*.m3u")
                if SNAPSHOT.fullmatch(path.name) and path.name != current
                and modified(path) < deadline]
    list(map(rmtree, cycles + versions))
    list(map(lambda path: path.unlink(), obsolete))
