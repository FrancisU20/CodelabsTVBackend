import json
import time
from collections.abc import Callable
from pathlib import Path

from broadcast import Broadcast
from budget import require
from sample import Sample
from state_files import replace_bytes


def pause(path: Path, delay: float) -> None:
    if not path.exists():
        replace_bytes(path, str(time.time() + delay).encode("ascii"))
    wait = float(path.read_text(encoding="ascii")) - time.time()
    if wait > 0:
        require(wait)
        time.sleep(wait)


def batch(
    path: Path,
    channels: list[Broadcast],
    measure: Callable[[list[Broadcast], Path], dict[str, Sample]],
) -> dict[str, Sample]:
    require()
    checkpoint = path.with_suffix(".json")
    keys = [channel.fingerprint for channel in channels]
    if checkpoint.exists():
        saved: list[tuple[str, str, str]] = json.loads(checkpoint.read_bytes())
        if [entry[0] for entry in saved] != keys:
            raise ValueError("checkpoint_mismatch")
        return {key: Sample(0, 0, "", failure=failure, marker=marker) for key, failure, marker in saved}
    readings = measure(channels, path)
    if readings.keys() != set(keys):
        raise ValueError("incomplete_batch")
    records = [(key, readings[key].failure, readings[key].marker) for key in keys]
    replace_bytes(checkpoint, json.dumps(records).encode("ascii"))
    return {key: readings[key] for key in keys}
