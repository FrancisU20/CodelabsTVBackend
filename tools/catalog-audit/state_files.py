import re
from pathlib import Path

HISTORY = Path("history.tsv")
REPORT = Path("verified.txt")
LEGACY_ENTRIES = Path("legacy.m3u")
CURRENT = "current"
VERSIONS = "versions"


class WriterBusy(BlockingIOError):
    pass


def current(root: Path) -> Path:
    pointer = root / CURRENT
    if not pointer.exists():
        return root
    name = pointer.read_text(encoding="ascii")
    directory = root / VERSIONS / name
    if not re.fullmatch(r"[0-9a-f]{32}", name) or not (directory / HISTORY).is_file():
        raise ValueError("invalid_current_version")
    return directory


def current_file(path: Path) -> Path:
    return current(path.parent) / path.name if Path(path.name) in (REPORT, HISTORY) else path


def replace_bytes(target: Path, payload: bytes) -> None:
    staged = target.with_name(target.name + ".part")
    staged.write_bytes(payload)
    staged.replace(target)
