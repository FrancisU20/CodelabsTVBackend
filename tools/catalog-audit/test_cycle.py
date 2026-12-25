import json
import os
import unittest
from collections.abc import Iterable
from contextlib import chdir, redirect_stdout
from datetime import UTC, datetime, timedelta
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from broadcast import SOURCE, Broadcast, catalog_entries
from budget import BudgetExpired
from cloud_job import SAMPLE_COUNT, execute
from delivery import receipt
from handler import lambda_handler
from history import REGIONAL, History
from media_request import WORKERS
from periodic import COMPLETE, PENDING, SENT, run, update
from publication import PUBLIC_REPORT, active, playlist_name, publish, selection
from retention import expire
from sample import Sample
from state_files import HISTORY, LEGACY_ENTRIES, REPORT, replace_bytes
from storage import Storage

START = datetime(2026, 3, 10, 1, tzinfo=UTC)
DAY = timedelta(days=1)


def feed(numbers: Iterable[int]) -> bytes:
    entries = [Broadcast(f"Canal{number}.ec@HD", f"https://example.org/live?stream={number}", f"Canal {number}")
               for number in numbers]
    return ("#EXTM3U\n" + "".join(entry.entry() for entry in entries)).encode()


def playable(channels: list[Broadcast], _path: Path, _workers: int, marker_only: bool) -> dict[str, Sample]:
    marker = "11" if marker_only else "10"
    return {channel.fingerprint: Sample(0, 0, "", marker=marker) for channel in channels}


class DailyCycleTest(unittest.TestCase):
    def setUp(self) -> None:
        root = Path(self.enterContext(TemporaryDirectory()))
        self.storage = Storage(root / "private", root / "public")
        self.download = self.enterContext(patch("daily_source.retrieve", return_value=(feed(range(10)), SOURCE)))
        self.audit = self.enterContext(patch("validation.audit", side_effect=playable))
        self.enterContext(patch("checkpoint.time.sleep"))
        self.context = Mock()
        self.context.get_remaining_time_in_millis.return_value = 90_000

    def invoke(self, instant: datetime = START) -> str:
        independent = Storage(self.storage.root, self.storage.public)
        return lambda_handler({"time": instant.isoformat()}, self.context, independent)

    def test_handler_cold_start_retains_missing_entry_while_publishing_addition(self) -> None:
        self.invoke()
        self.download.return_value = feed(range(1, 11)), SOURCE
        with patch("periodic.deliver") as delivery:
            self.assertEqual(COMPLETE, self.invoke(START + DAY))
            delivery.assert_not_called()
        stamp, keys = selection(self.storage.public / PUBLIC_REPORT)
        payload = (self.storage.public / playlist_name(stamp)).read_bytes()
        self.assertEqual(set(catalog_entries(feed(range(11)))), keys)
        self.assertEqual(keys, catalog_entries(payload).keys())
        self.assertEqual([1], list(History.load(self.storage.base / HISTORY).misses.values()))

    def test_handler_fresh_working_directory_recovers_from_durable_mount(self) -> None:
        self.invoke()
        self.download.return_value = feed(range(1, 11)), SOURCE
        with TemporaryDirectory() as empty, chdir(empty), patch("handler.MOUNT", self.storage.root.parent):
            self.assertEqual(COMPLETE, lambda_handler({"time": (START + DAY).isoformat()}, self.context))
            self.assertFalse(list(Path.cwd().iterdir()))
        self.assertEqual(11, len(active(self.storage.public / PUBLIC_REPORT)))

    def test_handler_source_download_interrupted_retries_same_day(self) -> None:
        self.download.side_effect = [ValueError("curl_28"), ValueError("http_503"), (feed(range(10)), SOURCE)]
        self.assertEqual(COMPLETE, self.invoke())
        self.assertEqual(10, len(active(self.storage.public / PUBLIC_REPORT)))

    def test_handler_duplicate_during_lock_and_after_success_only_commits_once(self) -> None:
        with self.storage.writer():
            self.assertEqual(PENDING, self.invoke())
        self.invoke()
        committed = self.storage.base
        self.assertEqual(COMPLETE, self.invoke())
        self.assertEqual(committed, self.storage.base)
        self.download.assert_called_once()

    def test_handler_interrupted_batch_reuses_source_order_and_completed_batch(self) -> None:
        self.download.return_value = feed(range(WORKERS + 1)), SOURCE

        def interrupt(channels: list[Broadcast], path: Path, workers: int, marker_only: bool) -> dict[str, Sample]:
            if path.name == "initial-1.tsv":
                raise BudgetExpired
            return playable(channels, path, workers, marker_only)

        self.audit.side_effect = interrupt
        self.assertEqual(PENDING, self.invoke())
        pending = self.audit.call_args.args[0]
        self.audit.reset_mock()
        self.audit.side_effect = playable
        self.assertEqual(COMPLETE, self.invoke())
        self.assertEqual(pending, self.audit.call_args_list[0].args[0])
        self.download.assert_called_once()

    def test_handler_interrupted_retry_observes_saved_pause_before_next_attempt(self) -> None:
        self.download.return_value = feed(range(1)), SOURCE
        key = next(iter(catalog_entries(feed(range(1)))))
        self.audit.side_effect = [{key: Sample(0, 0, "", failure="curl_28")}]
        self.context.get_remaining_time_in_millis.return_value = 8_000
        with patch("checkpoint.time.time", return_value=100):
            self.assertEqual(PENDING, self.invoke())
            self.assertEqual(PENDING, self.invoke())
        self.audit.assert_called_once()
        self.context.get_remaining_time_in_millis.return_value = 90_000
        self.audit.side_effect = playable
        self.invoke()
        self.assertEqual("initial-1-0.tsv", self.audit.call_args_list[1].args[1].name)

    def test_handler_history_write_failure_preserves_complete_private_base(self) -> None:
        self.invoke()
        prior = self.storage.base
        self.download.return_value = feed(range(11)), SOURCE
        with patch("history.History.save", side_effect=OSError), self.assertRaises(OSError):
            self.invoke(START + DAY)
        self.assertEqual(prior, self.storage.base)
        self.assertEqual(active(prior / REPORT), active(self.storage.public / PUBLIC_REPORT))
        self.audit.reset_mock()
        self.invoke(START + DAY)
        self.audit.assert_not_called()
        self.assertEqual(11, len(active(self.storage.base / REPORT)))

    def test_handler_interrupted_distribution_retries_after_commit_without_rescan(self) -> None:
        def interrupt(path: Path, payload: bytes) -> None:
            if path.name == PUBLIC_REPORT:
                raise OSError
            replace_bytes(path, payload)

        with patch("storage.replace_bytes", side_effect=interrupt), self.assertRaises(OSError):
            self.invoke()
        self.assertTrue(list(self.storage.public.glob("liquid-*.m3u")))
        self.assertFalse((self.storage.public / PUBLIC_REPORT).exists())
        self.audit.reset_mock()
        self.invoke()
        self.audit.assert_not_called()
        self.assertEqual(active(self.storage.base / REPORT), active(self.storage.public / PUBLIC_REPORT))

    def test_run_incomplete_legacy_source_preserves_report_and_advances_history(self) -> None:
        self.storage.root.mkdir()
        keys = set(catalog_entries(feed(range(11))))
        publish(self.storage.root / REPORT, keys, stamp=int((START - DAY).timestamp()))
        run(self.storage, START)
        self.assertEqual(keys, active(self.storage.base / REPORT))
        self.assertEqual((START - DAY).date(), History.load(self.storage.base / HISTORY).day)
        self.assertFalse((self.storage.public / PUBLIC_REPORT).exists())

    def test_handler_recovery_after_resume_excludes_restricted_and_runs_once_globally(self) -> None:
        self.download.return_value = feed(range(20)), SOURCE
        self.invoke()
        denied, *missing = list(catalog_entries(feed(range(4))))
        self.audit.reset_mock()

        def outage(channels: list[Broadcast], path: Path, workers: int, marker_only: bool) -> dict[str, Sample]:
            if path.name.startswith("movement"):
                raise BudgetExpired
            samples = playable(channels, path, workers, marker_only)
            if denied in samples:
                samples[denied].failure = "http_403"
            failures = {key: Sample(0, 0, "", failure="not_live") for key in missing if key in samples}
            return samples | failures

        self.audit.side_effect = outage
        self.assertEqual(PENDING, self.invoke(START + DAY))
        self.audit.side_effect = playable
        self.invoke(START + DAY)
        recoveries = [call.args for call in self.audit.call_args_list if call.args[1].name.startswith("recovery-")]
        self.assertEqual([5, 5], [args[2] for args in recoveries])
        self.assertEqual(set(missing), {channel.fingerprint for channel in recoveries[0][0]})
        self.assertEqual({denied: REGIONAL}, History.load(self.storage.base / HISTORY).misses)

    @patch("delivery.device", return_value="test-tv")
    @patch("delivery.run")
    def test_update_valid_receipt_but_both_files_missing_reinstalls_pair(self, command: Mock, _device: Mock) -> None:
        self.invoke()
        report = self.storage.base / REPORT
        stamp, _accepted = selection(report)
        playlist = self.storage.base / playlist_name(stamp)
        confirmation = receipt("test-tv", report.read_text().splitlines()[0])
        (self.storage.root / SENT).write_text(confirmation)
        command.side_effect = ["package:base.apk", "", "", "", "", playlist.read_text(), "", "", "", report.read_text()]
        with patch("periodic.local_storage", return_value=self.storage), patch("periodic.datetime") as clock:
            clock.now.return_value = START
            self.assertEqual(COMPLETE, update("adb", "test-tv"))
        pushed = [entry.args[0][-2] for entry in command.call_args_list if "push" in entry.args[0]]
        self.assertEqual([str(playlist), str(report)], pushed)

    def test_handler_rotating_legacy_absence_reconstructs_all_signals_on_second_day(self) -> None:
        self.storage.root.mkdir()
        legacy = set(catalog_entries(feed(range(10))))
        publish(self.storage.root / REPORT, legacy, stamp=int((START - DAY).timestamp()))
        History((START - 2 * DAY).date()).save(self.storage.root / HISTORY)
        self.download.return_value = feed(range(1, 11)), SOURCE
        self.invoke()
        partial = catalog_entries((self.storage.base / LEGACY_ENTRIES).read_bytes())
        self.assertEqual(legacy.intersection(catalog_entries(feed(range(1, 11)))), partial.keys())
        self.assertFalse((self.storage.public / PUBLIC_REPORT).exists())
        self.download.return_value = feed([0, *range(2, 11)]), SOURCE
        self.invoke(START + DAY)
        stamp, keys = selection(self.storage.public / PUBLIC_REPORT)
        self.assertEqual(set(catalog_entries(feed(range(11)))), keys)
        self.assertEqual(keys, catalog_entries((self.storage.public / playlist_name(stamp)).read_bytes()).keys())

    def test_execute_isolated_verification_does_not_consume_production_day(self) -> None:
        self.download.return_value = feed(range(65)), SOURCE
        delivery = Mock(prefix="catalog/verify")
        delivery.publish.return_value = SAMPLE_COUNT
        trial = Storage(self.storage.root.parent / "trial", self.storage.public)
        with redirect_stdout(None):
            execute(trial, START, delivery)
        self.assertEqual(SAMPLE_COUNT, len(active(trial.base / REPORT)))
        self.assertFalse(self.storage.root.exists())

    def test_execute_catalog_held_beyond_confirmation_day_reports_stale(self) -> None:
        delivery = Mock(prefix="catalog/daily")
        delivery.publish.return_value = 10
        stale = []
        for day in range(6):
            with redirect_stdout(StringIO()) as output:
                execute(self.storage, START + day * DAY, delivery)
            stale.append(json.loads(output.getvalue().splitlines()[-1])["StaleCatalog"])
            self.download.return_value = feed(range(4)), SOURCE
        self.assertEqual([0, 0, 0, 0, 1, 1], stale)

    def test_expire_archived_cycle_always_preserves_active_version(self) -> None:
        self.invoke()
        prior = self.storage.base
        self.invoke(START + DAY)
        interrupted = [self.storage.version(), self.storage.root / "cycles" / ("a" * 32)]
        interrupted[1].mkdir()
        recent = self.storage.version()
        list(map(lambda path: os.utime(path, (START.timestamp(), START.timestamp())), interrupted))
        expire(self.storage, (START + 35 * DAY).date())
        self.assertFalse(prior.exists() or any(path.exists() for path in interrupted))
        self.assertTrue(recent.exists())
        self.assertTrue((self.storage.base / REPORT).is_file())
