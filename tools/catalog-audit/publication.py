import base64
import re
import time
from pathlib import Path

from state_files import current_file, replace_bytes

MAX_DROP_PERCENT = 10
MIN_REMAINING_PERCENT = 50
MAX_COUNT = 40_000
MAX_REPORT_BYTES = 2_000_000
MAX_TIMESTAMP = 2**63 - 1
PUBLIC_REPORT = "liquid-verified.txt"
HEADER = re.compile(r"LIQUIDTV1 ([1-9][0-9]{0,18}) ([1-9][0-9]{0,4})")
DIGEST = re.compile(r"[A-Za-z0-9_-]{42}[AEIMQUYcgkosw048]")
HEX_DIGEST = re.compile(r"[a-f0-9]{64}")


def blocked(previous: set[str], accepted: set[str], confirmed: bool) -> bool:
    minimum = MIN_REMAINING_PERCENT if confirmed else 100 - MAX_DROP_PERCENT
    return not accepted or len(accepted) * 100 < len(previous) * minimum


def parse(payload: bytes) -> tuple[int, set[str]]:
    if not 0 < len(payload) <= MAX_REPORT_BYTES:
        raise ValueError("invalid_selection_size")
    header, *lines = payload.decode("ascii").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if lines and not lines[-1]:
        lines.pop()
    fields = HEADER.fullmatch(header)
    if fields is None or int(fields[1]) > MAX_TIMESTAMP:
        raise ValueError("invalid_selection_header")
    if not 0 < len(lines) == int(fields[2]) <= MAX_COUNT or len(set(lines)) != len(lines):
        raise ValueError("invalid_selection_count")
    if not all(map(DIGEST.fullmatch, lines)):
        raise ValueError("invalid_selection_digest")
    return int(fields[1]), set(lines)


def selection(report: Path) -> tuple[int, set[str]]:
    report = current_file(report)
    if not report.exists():
        return 0, set()
    with report.open("rb") as source:
        stamp, lines = parse(source.read(MAX_REPORT_BYTES + 1))
    keys = {base64.urlsafe_b64decode(line + "=").hex() for line in lines}
    return stamp, keys


def active(report: Path) -> set[str]:
    return selection(report)[1]


def playlist_name(stamp: int) -> str:
    return f"liquid-{stamp}.m3u"


def publish(report: Path, accepted: set[str], confirmed: bool = False, stamp: int | None = None) -> None:
    previous, prior = selection(report)
    if blocked(prior, accepted, confirmed):
        raise ValueError("sudden_drop")
    if len(accepted) > MAX_COUNT or not all(map(HEX_DIGEST.fullmatch, accepted)):
        raise ValueError("invalid_selection")
    version = max(int(time.time()), previous + 1) if stamp is None else stamp
    if not previous < version <= MAX_TIMESTAMP:
        raise ValueError("invalid_selection_version")
    hashes = [base64.urlsafe_b64encode(bytes.fromhex(key)).decode().rstrip("=") for key in sorted(accepted)]
    header = f"LIQUIDTV1 {version} {len(hashes)}"
    replace_bytes(report, ("\n".join([header, *hashes]) + "\n").encode("ascii"))
