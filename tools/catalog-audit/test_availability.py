import unittest
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
from unittest.mock import Mock, call, patch

import av
import m3u8

from broadcast import MAX_LINE, Broadcast, broadcasts
from decision import Decision
from delivery import deliver, receipt
from history import DAY, REGIONAL, History
from live_check import live_part, measure
from media_request import DISTRIBUTORS, allowed, redirect, retrieve
from periodic import due, select
from progress import advancing, moved
from publication import active, blocked, publish
from sample import Sample
from selection import generate
from station import Station
from validation import INITIAL, MOVEMENT, Validation


class AvailabilityTest(unittest.TestCase):
    def test_publish_failed_scan_preserves_prior_selection(self) -> None:
        with TemporaryDirectory() as location:
            report = Path(location) / "verified.txt"
            previous = {"ab" * 32, "cd" * 32, "ef" * 32}
            publish(report, previous)
            with self.assertRaises(ValueError):
                publish(report, {"ab" * 32})
            self.assertEqual(previous, active(report))

    def test_broadcasts_replaced_endpoint_changes_fingerprint(self) -> None:
        text = '#EXTM3U\n#EXTINF:-1 tvg-id="Canal.ec@SD",Canal\nhttps://example.org/live\n'
        self.assertNotEqual(broadcasts(text)[0].fingerprint, broadcasts(text.replace("live", "new"))[0].fingerprint)

    def test_broadcasts_unsupported_entries_keep_remaining_channels(self) -> None:
        text = ('#EXTM3U\n#EXTINF:-1 tvg-id="A.ec@SD",A\nrtmp://example.org/live\n'
                f'#EXTINF:-1 tvg-id="B.ec@SD",{"B" * MAX_LINE}\nhttps://example.org/long\n'
                '#EXTINF:-1 tvg-id="C.ec@SD",C\nhttps://example.org/live\n')
        self.assertEqual(["C.ec@SD"], [channel.guide for channel in broadcasts(text)])

    def test_allowed_private_parameters_or_service_port_rejected(self) -> None:
        self.assertFalse(allowed("https://example.org/live?token=sample", root=True))
        self.assertFalse(allowed("http://example.org:22/channel", root=True))

    def test_advancing_unchanged_or_missing_segment_excluded(self) -> None:
        with TemporaryDirectory() as location:
            before = Path(location) / "first"
            after = Path(location) / "last"
            before.write_text("stable old\nfrozen same\nmissing \n")
            after.write_text("stable new\nfrozen same\nmissing new\n")
            self.assertEqual({"stable"}, advancing(before, after))

    def test_live_part_insecure_child_of_secure_playlist_rejected(self) -> None:
        playlist = m3u8.loads("#EXTM3U\n#EXTINF:6,\nhttp://example.org/media.ts\n")
        with self.assertRaisesRegex(ValueError, "downgrade"):
            live_part(playlist, True)

    def test_live_part_mixed_playlist_rejected(self) -> None:
        playlist = m3u8.loads("#EXTM3U\n#EXTINF:6,\nhttps://example.org/first.ts\n#EXTINF:6,\nhttp://example.org/last.ts\n")
        with self.assertRaisesRegex(ValueError, "downgrade"):
            live_part(playlist, True)

    def test_redirect_only_reviewed_delivery_without_query_allowed(self) -> None:
        origin = "https://" + min(DISTRIBUTORS)
        self.assertTrue(redirect(origin + "/ts-a", origin + "/a.ts", 307))
        self.assertFalse(redirect(origin + "/ts-a", origin + "/a.ts?v=1", 307))
        other = "https://other.playouts.now.amagi.tv"
        self.assertFalse(redirect(other + "/ts-a", other + "/a.ts", 307))

    def test_broadcasts_comma_inside_quoted_attribute_preserves_channel_name(self) -> None:
        playlist = '#EXTM3U\n#EXTINF:-1 tvg-id="Movie.ec@SD" agent="one, two",Movie, Ecuador\nhttps://example.org/live\n'
        self.assertEqual("Movie, Ecuador", broadcasts(playlist)[0].label)

    def test_due_utc_boundary_runs_once_at_eight_in_guayaquil(self) -> None:
        last = date(2026, 3, 8)
        boundary = datetime(2026, 3, 10, 1, tzinfo=UTC)
        self.assertEqual(
            [False, True, False],
            [due(boundary - timedelta(seconds=1), last), due(boundary, last), due(boundary, last + DAY)],
        )

    def test_advance_consecutive_misses_hide_then_recover(self) -> None:
        first = date(2026, 3, 1)
        channel = {"ab" * 32}
        history = History().advance(first, channel, set())
        second = history.advance(first + DAY, channel, set())
        third = second.advance(first + 2 * DAY, channel, set())
        recovered = third.advance(first + 3 * DAY, set(), set())
        self.assertEqual([channel, set(), {}], [second.retained(channel), third.retained(channel), recovered.misses])

    def test_advance_gap_or_regional_denial_breaks_streak(self) -> None:
        first = date(2026, 3, 1)
        key = "cd" * 32
        prior = History(first, {key: 2})
        later = prior.advance(first + 2 * DAY, {key}, set())
        restricted = prior.advance(first + DAY, {key}, {key})
        self.assertEqual((1, REGIONAL, {key}), (later.misses[key], restricted.misses[key], restricted.retained({key})))

    def test_advance_duplicate_day_rejected(self) -> None:
        today = date(2026, 3, 1)
        with self.assertRaisesRegex(ValueError, "duplicate_cycle"):
            History(today).advance(today, set(), set())

    def test_select_mass_drop_requires_next_day_confirmation(self) -> None:
        with TemporaryDirectory() as folder:
            directory = Path(folder)
            report = directory / "verified.txt"
            ledger = directory / "history.tsv"
            prior = {f"{number:064x}" for number in range(10)}
            lost = {"00" * 32, "00" * 31 + "01"}
            start = date(2026, 3, 1)
            history = History(start, dict.fromkeys(lost, 2))
            scan = Validation(1, prior, {key: Sample(0, 0, "") for key in prior})
            with patch.multiple("periodic", REPORT=report, HISTORY=ledger, STATE=directory / "status.txt"):
                publish(report, prior)
                select(start + DAY, history, scan, prior - lost)
                self.assertEqual(prior, active(report))
                select(start + 2 * DAY, History.load(ledger), scan, prior - lost)
                self.assertEqual(prior - lost, active(report))

    def test_resolve_new_small_loss_does_not_reset_mass_drop_confirmation(self) -> None:
        keys = [f"{number:064x}" for number in range(100)]
        today = date(2026, 3, 10)
        prior = History(today - DAY, dict.fromkeys(keys[:21], 3), set(keys[:20]))
        scan = Validation(1, set(keys))
        self.assertFalse(Decision.resolve(today, prior, scan, set(keys[21:])).held)
        self.assertTrue(Decision.resolve(today, replace(prior, pending=set()), scan, set(keys[21:])).held)

    def test_blocked_strict_thresholds_preserve_empty_and_majority_guards(self) -> None:
        prior = {str(number) for number in range(10)}
        self.assertEqual(
            [False, True, True],
            [blocked(prior, prior - {"0"}, False), blocked(prior, {"0"}, True), blocked(set(), set(), True)],
        )

    @patch("tenacity.nap.time.sleep")
    @patch("validation.audit")
    def test_scan_retries_only_transient_signals_with_backoff(self, audit: Mock, pause: Mock) -> None:
        channel = Broadcast("Canal.ec@HD", "https://example.org/live", "Canal")
        denied = Broadcast("Otra.ec@HD", "https://example.org/other", "Otra")
        timeout = Sample(0, 0, "", failure="curl_28")
        success = Sample(0, 0, "", marker="next")
        retry = {channel.fingerprint: timeout}
        audit.side_effect = [retry | {denied.fingerprint: Sample(0, 0, "", failure="http_451")},
                             retry, retry, {channel.fingerprint: success}]
        scan = Validation(2, set())
        readings = scan.scan([channel, denied], INITIAL)
        self.assertEqual([call(5), call(15), call(30)], pause.call_args_list)
        self.assertEqual({denied.fingerprint}, scan.restricted)
        self.assertEqual([channel], audit.call_args.args[0])
        self.assertIs(success, readings[channel.fingerprint])

    @patch("tenacity.nap.time.sleep")
    @patch("validation.audit")
    def test_scan_missing_reference_requires_two_different_markers(self, audit: Mock, pause: Mock) -> None:
        channel = Broadcast("Canal.ec@HD", "https://example.org/live", "Canal")
        key = channel.fingerprint
        scan = Validation(1, {key}, {key: Sample(0, 0, "")})
        audit.side_effect = [{key: Sample(0, 0, "", marker=marker)} for marker in ("first", "first", "second")]
        measured = scan.scan([channel], MOVEMENT)
        self.assertEqual(("first", "second", 2), (scan.readings[key].marker, measured[key].marker, pause.call_count))

    def test_moved_numeric_segment_requires_positive_progress(self) -> None:
        self.assertEqual([False, False, False, True], [moved("101", marker) for marker in ("-2", "99", "101", "102")])

    @patch("live_check.examine", side_effect=av.InvalidDataError(123, "corrupt"))
    def test_measure_corrupt_fragment_preserves_transient_reason(self, _examine: Mock) -> None:
        channel = Broadcast("Canal.ec@HD", "https://example.org/live", "Canal")
        self.assertEqual("InvalidDataError", measure(channel).failure)

    @patch("media_request.socket.gethostbyname", return_value="1.1.1.1")
    @patch("media_request.subprocess.run")
    def test_retrieve_partial_body_preserves_restriction(self, transfer: Mock, _lookup: Mock) -> None:
        transfer.return_value = CompletedProcess([], 28, b"incomplete\n403\n")
        with self.assertRaisesRegex(ValueError, "http_403"):
            retrieve("https://example.org/live")

    def test_select_missing_source_entry_keeps_current_version(self) -> None:
        with TemporaryDirectory() as folder:
            directory = Path(folder)
            report = directory / "verified.txt"
            prior = {f"{number:064x}" for number in range(10)}
            current = prior - {"00" * 32, "00" * 31 + "01"}
            scan = Validation(1, prior, {key: Sample(0, 0, "") for key in current})
            with (
                patch.multiple("periodic", REPORT=report, HISTORY=directory / "history.tsv", STATE=directory / "status.txt"),
                patch("periodic.publish") as publisher,
            ):
                select(date(2026, 3, 1), History(), scan, current)
            publisher.assert_not_called()

    @patch("live_check.retrieve", return_value=(b"\xef\xbb\xbf#EXTM3U\n#EXTINF:10,\na.ts\n", "https://example.org/live"))
    def test_measure_playlist_with_byte_order_mark_accepted(self, _retrieve: Mock) -> None:
        self.assertEqual("", measure(Broadcast("A.ec@SD", "https://example.org/live", "A"), True).failure)

    def test_live_part_negative_media_sequence_rejected(self) -> None:
        playlist = m3u8.loads("#EXTM3U\n#EXT-X-MEDIA-SEQUENCE:-3\n#EXTINF:6,\nhttps://example.org/part.ts\n")
        with self.assertRaisesRegex(ValueError, "not_live"):
            live_part(playlist, True)

    @patch("validation.sleep")
    @patch("validation.audit")
    def test_recover_mass_failure_rechecks_only_missing_local_signals(self, audit: Mock, _pause: Mock) -> None:
        local = Broadcast("Local.ec@HD", "https://example.org/live", "Local")
        denied = Broadcast("Geo.ec@HD", "https://example.org/region", "Geo")
        scan = Validation(15, {local.fingerprint, denied.fingerprint}, restricted={denied.fingerprint})
        audit.side_effect = [{local.fingerprint: Sample(0, 0, "", marker=marker)} for marker in ("10", "11")]
        recovered = scan.recover([local, denied], set())
        self.assertEqual({local.fingerprint}, recovered)
        self.assertEqual([call([local], Path("recovery.tsv"), 5, False),
                          call([local], Path("recovery-movement.tsv"), 5, True)], audit.call_args_list)

    @patch("validation.audit")
    def test_recover_ten_percent_loss_skips_extra_pass(self, audit: Mock) -> None:
        channel = Broadcast("Canal.ec@HD", "https://example.org/live", "Canal")
        stable = {f"{number:064x}" for number in range(9)}
        scan = Validation(15, stable | {channel.fingerprint})
        scan.recover([channel], stable)
        audit.assert_not_called()

    @patch("delivery.device", return_value="test-tv")
    @patch("delivery.run")
    def test_deliver_new_application_uses_its_private_catalog(self, command: Mock, _device: Mock) -> None:
        with TemporaryDirectory() as folder:
            report = Path(folder) / "verified.txt"
            report.write_text("selection")
            command.side_effect = ["package:base.apk", "", "", "", "selection"]
            self.assertTrue(deliver("adb", "test-tv", report))
            self.assertIn("com.codelabs.tv", command.call_args_list[0].args[0])
            self.assertEqual("/sdcard/Android/data/com.codelabs.tv/files/liquid-verified.txt", command.call_args.args[0][-1])

    def test_receipt_previous_installation_cannot_skip_delivery(self) -> None:
        version = "LIQUIDTV1 123 1"
        current = receipt("test-tv", version)
        with patch("delivery.APPLICATION_ID", "example.previous"):
            previous = receipt("test-tv", version)
        self.assertNotIn(current, {version, previous, receipt("other-tv", version)})

    def test_generate_offline_seed_uses_new_package_in_export(self) -> None:
        with TemporaryDirectory() as folder:
            output = Path(folder) / "generated"
            station = Station("local", 1, "Local", "Local", "EC", "TV", "", ["https://example.org/stream"], "test", True)
            sample = Sample(1, 0, "", height=720, sound="aac", fps=30, seconds=6)
            generate([station], [sample], output)
            self.assertEqual("package com.codelabs.tv.data", (output / "CatalogSeed.kt").read_text().splitlines()[0])
