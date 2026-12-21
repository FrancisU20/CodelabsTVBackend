from dataclasses import dataclass, field
from pathlib import Path
from time import sleep

from tenacity import Retrying, retry_if_result, wait_chain, wait_fixed

from broadcast import Broadcast
from live_check import audit
from media_request import RESTRICTED_STATUSES
from progress import advancing, moved, snapshot
from publication import blocked
from sample import Sample

DELAYS = (5, 15, 30)
RECOVERY_WORKERS = 5
RESTRICTED = frozenset(f"http_{code}" for code in RESTRICTED_STATUSES)
TRANSIENT = frozenset({
    "curl_7", "curl_18", "curl_28", "curl_35", "curl_52", "curl_55", "curl_56", "curl_92",
    "gaierror", "TimeoutExpired", "TimeoutError", "http_408", "http_429", "http_500", "http_502",
    "http_503", "http_504", "no_audio", "no_video", "InvalidDataError",
})
INITIAL = "initial"
CONFIRMATION = "confirmation"
MOVEMENT = "movement"
FIRST = Path("begin.txt")
LAST = Path("end.txt")


@dataclass
class Validation:
    workers: int
    previous: set[str]
    readings: dict[str, Sample] = field(default_factory=dict)
    restricted: set[str] = field(default_factory=set)

    def pending(self, key: str, sample: Sample, stage: str) -> bool:
        if sample.failure:
            return sample.failure in TRANSIENT
        if stage != MOVEMENT:
            return not sample.marker
        if not self.readings[key].marker:
            self.readings[key].marker = sample.marker
            return True
        return not moved(self.readings[key].marker, sample.marker)

    def observe(self, channels: list[Broadcast], path: Path, workers: int, marker_only: bool) -> dict[str, Sample]:
        samples = audit(channels, path, workers, marker_only)
        self.restricted.update(key for key, sample in samples.items() if sample.failure in RESTRICTED)
        return samples

    def scan(self, channels: list[Broadcast], stage: str) -> dict[str, Sample]:
        pending = {channel.fingerprint: channel for channel in channels}
        completed: dict[str, Sample] = {}
        attempt = 0

        def batch() -> bool:
            nonlocal attempt, pending
            suffix = f"-{attempt}" if attempt else ""
            path = Path(f"{stage}{suffix}.tsv")
            samples = self.observe(list(pending.values()), path, self.workers, stage == MOVEMENT)
            completed.update(samples)
            pending = {key: pending[key] for key, sample in samples.items() if self.pending(key, sample, stage)}
            attempt += 1
            return bool(pending) and attempt <= len(DELAYS)

        delays = wait_chain(*map(wait_fixed, DELAYS))
        Retrying(retry=retry_if_result(bool), wait=delays)(batch)
        return completed

    def confirm(self, candidates: list[Broadcast]) -> None:
        working = {key for key, sample in self.readings.items() if not sample.failure}
        changed = self.previous ^ working
        repeat = [channel for channel in candidates if channel.fingerprint in changed
                  and self.readings[channel.fingerprint].failure not in TRANSIENT]
        self.readings.update(self.scan(repeat, CONFIRMATION))

    def recover(self, candidates: list[Broadcast], verified: set[str]) -> set[str]:
        if not self.previous or not blocked(self.previous, verified & self.previous, False):
            return set()
        missing = self.previous - verified - self.restricted
        retry = [channel for channel in candidates if channel.fingerprint in missing]
        if not retry:
            return set()
        workers = min(RECOVERY_WORKERS, self.workers)
        resumed = self.observe(retry, Path("recovery.tsv"), workers, False)
        playable = [channel for channel in retry if not resumed[channel.fingerprint].failure]
        if not playable:
            return set()
        sleep(DELAYS[0])
        final = self.observe(playable, Path("recovery-movement.tsv"), workers, True)
        return {key for key, sample in final.items()
                if not sample.failure and moved(resumed[key].marker, sample.marker)}

    def verify(self, candidates: list[Broadcast]) -> set[str]:
        self.readings = self.scan(candidates, INITIAL)
        self.confirm(candidates)
        playable = [channel for channel in candidates if not self.readings[channel.fingerprint].failure]
        sleep(DELAYS[0])
        final = self.scan(playable, MOVEMENT)
        snapshot(self.readings, FIRST)
        snapshot(final, LAST)
        verified = advancing(FIRST, LAST)
        verified.update(self.recover(candidates, verified))
        self.restricted.difference_update(verified)
        return verified
