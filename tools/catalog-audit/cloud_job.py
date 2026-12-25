import json
import os
import sys
import time
from datetime import UTC, date, datetime
from pathlib import Path

import boto3

from budget import budget
from daily_source import DailySource
from failure import code
from history import History
from periodic import COMPLETE, LOCAL_TIME, STATE, run
from publication import PUBLIC_REPORT, selection
from retention import expire
from s3_catalog import S3Catalog
from state_files import HISTORY
from storage import Storage

ROOT = Path("/mnt/catalog")
MAX_SECONDS = 90 * 60
VERIFY = "verify"
DAILY = "daily"
SAMPLE_COUNT = 30
MAX_AGE_DAYS = 1
METRICS = {"Namespace": "CodelabsTV", "Dimensions": [["Mode"]], "Metrics": [{"Name": "StaleCatalog", "Unit": "Count"}]}


def measure_age(stamp: int, today: date) -> None:
    age = (today - datetime.fromtimestamp(stamp, LOCAL_TIME).date()).days
    print(json.dumps({"_aws": {"Timestamp": round(time.time() * 1000), "CloudWatchMetrics": [METRICS]},
                      "Mode": DAILY, "StaleCatalog": int(age > MAX_AGE_DAYS), "age_days": age}))


def execute(storage: Storage, scheduled: datetime, delivery: S3Catalog) -> None:
    local = scheduled.astimezone(LOCAL_TIME)
    testing = delivery.prefix == "catalog/verify"
    if testing:
        with storage.writer():
            if History.load(storage.base / HISTORY).day < local.date():
                DailySource.pin(storage, local, SAMPLE_COUNT)
    if run(storage, local, scheduled=not testing) != COMPLETE:
        raise TimeoutError("validation_pending")
    with storage.writer():
        if History.load(storage.base / HISTORY).day < local.date():
            raise ValueError("invalid_schedule")
        published = delivery.publish(storage.public)
        stamp, _keys = selection(storage.public / PUBLIC_REPORT)
        expire(storage, local.date())
        summary = (storage.root / STATE.name).read_text().split(maxsplit=1)[-1].strip()
        print(json.dumps({"stage": "published", "scope": delivery.prefix, "version": stamp,
                          "signals": published, "validation": summary}))
        if not testing:
            measure_age(stamp, local.date())


def main() -> None:
    os.umask(0o077)
    mode = os.environ["CATALOG_MODE"]
    if mode not in (VERIFY, DAILY):
        raise ValueError("invalid_mode")
    scheduled = datetime.fromisoformat(os.environ["SCHEDULED_TIME"])
    if scheduled.tzinfo is None or scheduled > datetime.now(UTC):
        raise ValueError("invalid_time")
    root = ROOT / mode
    storage = Storage(root / "private", root / "public")
    client = boto3.client("s3")
    delivery = S3Catalog(client, os.environ["CATALOG_BUCKET"], f"catalog/{mode}")
    started = time.monotonic()
    print(json.dumps({"stage": "starting", "mode": mode, "day": scheduled.astimezone(LOCAL_TIME).date().isoformat()}))
    with budget(MAX_SECONDS):
        execute(storage, scheduled, delivery)
    print(json.dumps({"stage": "complete", "elapsed": round(time.monotonic() - started, 2)}))


if __name__ == "__main__":
    try:
        main()
    except Exception as failure:
        print(json.dumps({"stage": "failed", "error": code(failure)}))
        sys.exit(1)
