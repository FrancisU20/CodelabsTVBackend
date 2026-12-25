import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from broadcast import catalog_entries, render
from publication import (
    MAX_COUNT,
    MAX_REPORT_BYTES,
    PUBLIC_REPORT,
    parse,
    playlist_name,
    publish,
    selection,
)

FIXTURES = Path(__file__).parent / "fixtures" / "contract"
VERSION = 1_700_000_000


class ContractTest(unittest.TestCase):
    def test_publish_three_variants_match_shared_android_fixture(self) -> None:
        payload = (FIXTURES / playlist_name(VERSION)).read_bytes()
        entries = catalog_entries(payload)
        with TemporaryDirectory() as folder:
            report = Path(folder) / PUBLIC_REPORT
            publish(report, set(entries), stamp=VERSION)
            self.assertEqual((FIXTURES / PUBLIC_REPORT).read_bytes(), report.read_bytes())
            stamp, keys = selection(report)
        self.assertEqual((VERSION, 3, 1), (stamp, len(keys), len({channel.guide for channel in entries.values()})))
        self.assertEqual(payload, render(entries, keys))

    def test_parse_invalid_shared_android_fixtures_rejected(self) -> None:
        def reject(path: Path) -> None:
            with self.subTest(name=path.name), self.assertRaises(ValueError):
                selection(path)

        invalid = list(FIXTURES.glob("invalid-*.txt"))
        self.assertTrue(invalid)
        list(map(reject, invalid))

    def test_publish_count_over_limit_does_not_replace_report(self) -> None:
        keys = {f"{number:064x}" for number in range(MAX_COUNT + 1)}
        with TemporaryDirectory() as folder:
            report = Path(folder) / PUBLIC_REPORT
            with self.assertRaises(ValueError):
                publish(report, keys, stamp=VERSION)
            self.assertFalse(report.exists())

    def test_parse_oversized_payload_rejected_before_decoding(self) -> None:
        with self.assertRaisesRegex(ValueError, "invalid_selection_size"):
            parse(b"X" * (MAX_REPORT_BYTES + 1))

    def test_catalog_entries_incompatible_ids_groups_and_credentials_excluded(self) -> None:
        entry = '#EXTINF:-1 tvg-id="Canal.ec@HD" group-title="TV",Canal\nhttps://example.org/live\n'
        versions = [entry, entry.replace("@HD", "@HD|"), entry.replace("TV", "Adultos"), entry.replace("live", "live?token=test")]
        self.assertEqual(1, len(catalog_entries(("#EXTM3U\n" + "".join(versions)).encode())))

    def test_catalog_entries_undecodable_channel_keeps_remaining_channels(self) -> None:
        payload = (b'#EXTM3U\n#EXTINF:-1 tvg-id="A.ec@HD",A\xff\nhttps://example.org/a\n'
                   b'#EXTINF:-1 tvg-id="B.ec@HD",B\nhttps://example.org/b\n')
        self.assertEqual(["B.ec@HD"], [channel.guide for channel in catalog_entries(payload).values()])
