import base64
import time
from pathlib import Path

MAX_DROP_PERCENT = 10
MIN_REMAINING_PERCENT = 50


def blocked(previous: set[str], accepted: set[str], confirmed: bool) -> bool:
    minimum = MIN_REMAINING_PERCENT if confirmed else 100 - MAX_DROP_PERCENT
    return not accepted or len(accepted) * 100 < len(previous) * minimum


def active(report: Path) -> set[str]:
    if not report.exists():
        return set()
    lines = report.read_text().splitlines()
    if len(lines) < 2 or lines[0].split()[2] != str(len(lines) - 1):
        raise ValueError("invalid_selection")
    return {base64.urlsafe_b64decode(line + "=").hex() for line in lines[1:]}


def publish(report: Path, accepted: set[str], confirmed: bool = False) -> None:
    if blocked(active(report), accepted, confirmed):
        raise ValueError("sudden_drop")
    hashes = [base64.urlsafe_b64encode(bytes.fromhex(key)).decode().rstrip("=") for key in sorted(accepted)]
    header = f"LIQUIDTV1 {int(time.time())} {len(hashes)}"
    staged = report.with_suffix(".part")
    staged.write_text("\n".join([header, *hashes]) + "\n", encoding="ascii")
    staged.replace(report)
