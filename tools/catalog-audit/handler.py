from datetime import UTC, datetime
from pathlib import Path
from typing import TypedDict

from budget import budget
from invocation import Invocation
from periodic import run
from storage import Storage

MOUNT = Path("/mnt/catalog")


class Schedule(TypedDict, total=False):
    time: str


def lambda_handler(event: Schedule, context: Invocation, storage: Storage | None = None) -> str:
    with budget(context.get_remaining_time_in_millis() / 1000):
        if storage is None:
            if not MOUNT.is_dir():
                raise RuntimeError("durable_storage_required")
            storage = Storage(MOUNT / "private", MOUNT / "public")
        scheduled = datetime.fromisoformat(event["time"]) if "time" in event else datetime.now(UTC)
        if scheduled.tzinfo is None:
            raise ValueError("timezone_required")
        return run(storage, scheduled)
