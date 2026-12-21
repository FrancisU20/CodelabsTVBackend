import fcntl
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from broadcast import catalog_entries
from budget import require
from history import History
from publication import PUBLIC_REPORT, playlist_name, selection
from state_files import (
    CURRENT,
    HISTORY,
    REPORT,
    VERSIONS,
    WriterBusy,
    current,
    replace_bytes,
)


@dataclass(frozen=True)
class Storage:
    root: Path
    public: Path

    @contextmanager
    def writer(self) -> Iterator[None]:
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.root.resolve().is_relative_to(self.public.resolve()):
            raise ValueError("private_storage_required")
        with (self.root / "maintenance.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as failure:
                raise WriterBusy from failure
            yield

    @property
    def base(self) -> Path:
        return current(self.root)

    def version(self) -> Path:
        directory = self.root / VERSIONS / uuid4().hex
        directory.mkdir(mode=0o700, parents=True)
        return directory

    def commit(self, directory: Path, history: History) -> None:
        history.save(directory / HISTORY)
        require()
        replace_bytes(self.root / CURRENT, directory.name.encode("ascii"))

    def distribute(self) -> None:
        report = self.base / REPORT
        stamp, accepted = selection(report)
        playlist = report.parent / playlist_name(stamp)
        if not stamp or not playlist.is_file():
            return
        payload = playlist.read_bytes()
        if catalog_entries(payload).keys() != accepted:
            raise ValueError("inconsistent_version")
        self.public.mkdir(parents=True, exist_ok=True)
        destination = self.public / playlist.name
        if destination.exists() and destination.read_bytes() != payload:
            raise ValueError("version_collision")
        if not destination.exists():
            replace_bytes(destination, payload)
        require()
        manifest = self.public / PUBLIC_REPORT
        if manifest.exists() and manifest.read_bytes() == report.read_bytes():
            return
        if selection(manifest)[0] >= stamp:
            raise ValueError("publication_regression")
        replace_bytes(manifest, report.read_bytes())
