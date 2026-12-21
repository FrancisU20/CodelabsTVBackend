from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from botocore.exceptions import ClientError

from broadcast import MAX_CATALOG, catalog_entries
from publication import MAX_REPORT_BYTES, PUBLIC_REPORT, parse, playlist_name, selection

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

IMMUTABLE = "private, max-age=86400, immutable"
CURRENT = "private, no-store"


@dataclass(frozen=True)
class S3Catalog:
    client: "S3Client"
    bucket: str
    prefix: str

    def read(self, key: str, limit: int) -> tuple[bytes, str]:
        entry = self.client.get_object(Bucket=self.bucket, Key=key)
        with entry["Body"] as stream:
            content = stream.read(limit + 1)
        if len(content) > limit or len(content) != entry["ContentLength"]:
            raise ValueError("invalid_object_size")
        return content, entry["ETag"]

    def create(self, key: str, content: bytes, cache: str) -> None:
        try:
            self.client.put_object(Bucket=self.bucket, Key=key, Body=content, IfNoneMatch="*",
                                   ContentType="text/plain; charset=utf-8", CacheControl=cache)
        except ClientError as failure:
            if failure.response["Error"]["Code"] != "PreconditionFailed":
                raise

    def advance(self, manifest: bytes, stamp: int) -> None:
        key = f"{self.prefix}/{PUBLIC_REPORT}"
        self.create(key, manifest, CURRENT)
        prior, version = self.read(key, MAX_REPORT_BYTES)
        if prior == manifest:
            return
        if parse(prior)[0] >= stamp:
            raise ValueError("stale_manifest")
        self.client.put_object(Bucket=self.bucket, Key=key, Body=manifest, IfMatch=version,
                               ContentType="text/plain; charset=utf-8", CacheControl=CURRENT)
        if self.read(key, MAX_REPORT_BYTES)[0] != manifest:
            raise ValueError("manifest_mismatch")

    def publish(self, folder: Path) -> int:
        manifest = (folder / PUBLIC_REPORT).read_bytes()
        stamp, hashes = selection(folder / PUBLIC_REPORT)
        name = playlist_name(stamp)
        payload = (folder / name).read_bytes()
        if hashes != catalog_entries(payload).keys():
            raise ValueError("invalid_snapshot")
        key = f"{self.prefix}/{name}"
        self.create(key, payload, IMMUTABLE)
        if self.read(key, MAX_CATALOG)[0] != payload:
            raise ValueError("snapshot_collision")
        self.advance(manifest, stamp)
        return len(hashes)
