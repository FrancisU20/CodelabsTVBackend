import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
from threading import Barrier, Lock
from unittest.mock import Mock, patch

import probe
from broadcast import Broadcast
from budget import BudgetExpired, budget
from failure import code
from live_check import audit
from media_request import HOST_LIMIT, WORKERS, retrieve, slots
from sample import Sample

ADDRESS = "https://example.org/live"


class TransportTest(unittest.TestCase):
    def test_code_failure_reports_reason_without_free_text(self) -> None:
        failures = [ValueError("stale_manifest"), ValueError("bad https://example.org/key"), KeyError("secret")]
        self.assertEqual(["stale_manifest", "ValueError", "KeyError"], list(map(code, failures)))

    @patch("media_request.socket.gethostbyname", return_value="1.1.1.1")
    @patch("media_request.subprocess.run", return_value=CompletedProcess([], 0, b"media\n200\n"))
    def test_retrieve_common_transfer_preserves_historical_policy(self, transfer: Mock, _lookup: Mock) -> None:
        self.assertEqual(b"media", probe.retrieve(ADDRESS, "example.org"))
        self.assertEqual((b"media", ADDRESS), retrieve(ADDRESS))
        with self.assertRaises(ValueError):
            probe.retrieve(ADDRESS, "other.org")
        self.assertEqual([22, 12], [entry.kwargs["timeout"] for entry in transfer.call_args_list])

    @patch("media_request.socket.gethostbyname", return_value="127.0.0.1")
    @patch("media_request.subprocess.run")
    def test_retrieve_historical_and_daily_disallow_private_endpoint(self, transfer: Mock, _lookup: Mock) -> None:
        with self.assertRaisesRegex(ValueError, "private"):
            probe.retrieve(ADDRESS, "example.org")
        with self.assertRaisesRegex(ValueError, "private"):
            retrieve(ADDRESS)
        transfer.assert_not_called()

    def test_audit_unexpected_error_only_fails_its_channel(self) -> None:
        broken, healthy = (Broadcast(f"{name}.ec@HD", f"{ADDRESS}/{name}", name) for name in ("A", "B"))

        def examine(channel: Broadcast, sample: Sample, _marker_only: bool) -> None:
            if channel == broken:
                raise RuntimeError("decoder state")
            sample.marker = "10"

        with patch("live_check.examine", side_effect=examine), TemporaryDirectory() as folder:
            samples = audit([broken, healthy], Path(folder) / "sample.tsv")
        self.assertEqual(("RuntimeError", "10"), (samples[broken.fingerprint].failure, samples[healthy.fingerprint].marker))

    @patch("media_request.socket.gethostbyname", return_value="1.1.1.1")
    @patch("media_request.subprocess.run")
    def test_audit_deadline_during_transfer_stops_batch_without_false_failure(self, transfer: Mock, _lookup: Mock) -> None:
        channel = Broadcast("Canal.ec@HD", ADDRESS, "Canal")
        with patch("budget.time.monotonic", return_value=100) as clock, TemporaryDirectory() as folder:
            def expire(*_arguments: list[str], **_options: bytes | bool | float) -> CompletedProcess[bytes]:
                clock.return_value = 101
                return CompletedProcess([], 28, b"\n000\n")

            transfer.side_effect = expire
            with budget(6), self.assertRaises(BudgetExpired):
                audit([channel], Path(folder) / "sample.tsv")
        self.assertEqual(1, transfer.call_args.kwargs["timeout"])

    @patch("media_request.socket.gethostbyname", return_value="1.1.1.1")
    @patch("media_request.subprocess.run")
    def test_retrieve_simultaneous_requests_share_three_domain_slots(self, transfer: Mock, _lookup: Mock) -> None:
        concurrent = maximum = 0
        lock = Lock()
        barrier = Barrier(HOST_LIMIT, timeout=5)

        def measure(*_arguments: list[str], **_options: bytes | bool | float) -> CompletedProcess[bytes]:
            nonlocal concurrent, maximum
            with lock:
                concurrent += 1
                maximum = max(maximum, concurrent)
            barrier.wait()
            with lock:
                concurrent -= 1
            return CompletedProcess([], 0, b"media\n200\n")

        transfer.side_effect = measure
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            list(pool.map(retrieve, [ADDRESS] * WORKERS))
        self.assertEqual(HOST_LIMIT, maximum)

    def test_slots_active_semaphore_survives_cache_pressure(self) -> None:
        active = slots("example.org")
        list(map(slots, (f"{number}.org" for number in range(8_193))))
        self.assertIs(active, slots("example.org"))
