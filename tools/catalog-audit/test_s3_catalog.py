import io
import unittest
from pathlib import Path
from unittest.mock import Mock

from botocore.exceptions import ClientError

from publication import PUBLIC_REPORT, playlist_name
from s3_catalog import CURRENT, S3Catalog

FIXTURES = Path(__file__).parent / "fixtures" / "contract"
STAMP = 1_700_000_000
NAME = playlist_name(STAMP)
MANIFEST = (FIXTURES / PUBLIC_REPORT).read_bytes()
PLAYLIST = (FIXTURES / NAME).read_bytes()


def object_body(payload: bytes) -> dict[str, io.BytesIO | int | str]:
    return {"Body": io.BytesIO(payload), "ContentLength": len(payload), "ETag": "prior"}


class S3CatalogTest(unittest.TestCase):
    def setUp(self) -> None:
        self.client = Mock()
        self.delivery = S3Catalog(self.client, "catalog-bucket", "catalog/verify")
        self.exists = ClientError({"Error": {"Code": "PreconditionFailed"}}, "PutObject")

    def test_publish_new_version_writes_verified_snapshot_before_conditional_pointer(self) -> None:
        older = MANIFEST.replace(str(STAMP).encode(), str(STAMP - 1).encode())
        self.client.put_object.side_effect = [None, self.exists, None]
        self.client.get_object.side_effect = list(map(object_body, [PLAYLIST, older, MANIFEST]))
        self.assertEqual(3, self.delivery.publish(FIXTURES))
        first = self.client.put_object.call_args_list[0].kwargs
        self.assertEqual(("catalog/verify/" + NAME, "*"), (first["Key"], first["IfNoneMatch"]))
        self.client.put_object.assert_called_with(
            Bucket="catalog-bucket", Key="catalog/verify/" + PUBLIC_REPORT, IfMatch="prior",
            Body=MANIFEST, CacheControl=CURRENT, ContentType="text/plain; charset=utf-8",
        )

    def test_publish_failed_pointer_then_retry_preserves_immutable_snapshot(self) -> None:
        self.client.put_object.side_effect = [None, TimeoutError, self.exists, None]
        self.client.get_object.side_effect = list(map(object_body, [PLAYLIST, PLAYLIST, MANIFEST]))
        with self.assertRaises(TimeoutError):
            self.delivery.publish(FIXTURES)
        self.assertEqual(3, self.delivery.publish(FIXTURES))

    def test_publish_version_collision_never_changes_manifest(self) -> None:
        self.client.put_object.side_effect = self.exists
        self.client.get_object.return_value = object_body(b"different")
        with self.assertRaisesRegex(ValueError, "snapshot_collision"):
            self.delivery.publish(FIXTURES)
        self.client.put_object.assert_called_once()

    def test_publish_newer_remote_manifest_rejects_regression(self) -> None:
        newer = MANIFEST.replace(str(STAMP).encode(), str(STAMP + 1).encode())
        self.client.put_object.side_effect = self.exists
        self.client.get_object.side_effect = list(map(object_body, [PLAYLIST, newer]))
        with self.assertRaisesRegex(ValueError, "stale_manifest"):
            self.delivery.publish(FIXTURES)
