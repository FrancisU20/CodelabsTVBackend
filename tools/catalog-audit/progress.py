from pathlib import Path

from sample import Sample


def snapshot(readings: dict[str, Sample], path: Path) -> None:
    markers = (f"{key} {sample.marker}\n" for key, sample in readings.items() if not sample.failure)
    path.write_text("".join(markers), encoding="ascii")


def moved(before: str, after: str) -> bool:
    if not before or not after or before.startswith("-") or after.startswith("-"):
        return False
    if before.isdecimal() and after.isdecimal():
        return int(after) > int(before)
    return before != after


def advancing(before: Path, after: Path) -> set[str]:
    start = dict(line.partition(" ")[::2] for line in before.read_text().splitlines())
    end = dict(line.partition(" ")[::2] for line in after.read_text().splitlines())
    return {key for key, marker in end.items() if moved(start.get(key, ""), marker)}
