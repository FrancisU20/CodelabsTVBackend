import base64
import hashlib
import json
import os
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import boto3
from botocore.exceptions import BotoCoreError, ClientError
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from device_access import DeviceAccess
from failure import code

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

REGISTRY = "private/devices.json"
REGISTRY_LIMIT = 32768
PARAMETER = "/codelabs/tv/signing/private"
PREFIX = "catalog/daily/renewals"
WRITTEN = "written"
CURRENT = "current"


def enrolled(payload: bytes) -> list[str]:
    if len(payload) > REGISTRY_LIMIT:
        raise ValueError("registry_size")
    entries = json.loads(payload)
    if not isinstance(entries, list) or not all(isinstance(entry, str) for entry in entries):
        raise ValueError("invalid_registry")
    if len(set(entries)) != len(entries):
        raise ValueError("duplicate_device")
    return entries


def rejection(failure: Exception) -> str:
    if isinstance(failure, ClientError):
        return str(failure.response["Error"]["Code"])
    return code(failure)


def signer() -> DeviceAccess:
    parameter = boto3.client("ssm").get_parameter(Name=PARAMETER, WithDecryption=True)
    private = serialization.load_pem_private_key(parameter["Parameter"]["Value"].encode(), password=None)
    if not isinstance(private, rsa.RSAPrivateKey):
        raise ValueError("invalid_signer")
    return DeviceAccess(os.environ["CATALOG_DOMAIN"], os.environ["READER_KEY_ID"], private)


@dataclass(frozen=True)
class Renewal:
    client: "S3Client"
    bucket: str
    access: DeviceAccess
    issued: datetime

    def publish(self, device: bytes) -> bool:
        name = f"{PREFIX}/{hashlib.sha256(device).hexdigest()}.bin"
        encrypted = self.access.seal(device, self.issued)
        day = self.issued.date().isoformat()
        try:
            self.client.put_object(Bucket=self.bucket, Key=name, Body=encrypted, IfNoneMatch="*",
                                   Metadata={"issued": day}, CacheControl="private, no-store")
            return True
        except ClientError as failure:
            if failure.response["Error"]["Code"] != "PreconditionFailed":
                raise
        prior = self.client.head_object(Bucket=self.bucket, Key=name)
        if prior["Metadata"]["issued"] >= day:
            return False
        self.client.put_object(Bucket=self.bucket, Key=name, Body=encrypted, IfMatch=prior["ETag"],
                               Metadata={"issued": day}, CacheControl="private, no-store")
        return True

    def attempt(self, entry: str) -> str:
        try:
            return WRITTEN if self.publish(base64.b64decode(entry, validate=True)) else CURRENT
        except (ValueError, UnsupportedAlgorithm, ClientError, BotoCoreError) as failure:
            return rejection(failure)

    def run(self) -> None:
        registry = self.client.get_object(Bucket=self.bucket, Key=REGISTRY)
        with registry["Body"] as stream:
            devices = enrolled(stream.read(REGISTRY_LIMIT + 1))
        outcomes = Counter(map(self.attempt, devices))
        print(json.dumps({"stage": "renewed", "devices": len(devices), "outcomes": outcomes}))
        if outcomes.keys() - {WRITTEN, CURRENT}:
            raise ValueError("rejected_devices")


if __name__ == "__main__":
    try:
        Renewal(boto3.client("s3"), os.environ["CATALOG_BUCKET"], signer(), datetime.now(UTC)).run()
    except Exception as failure:
        print(json.dumps({"stage": "renewal_failed", "error": code(failure)}))
        sys.exit(1)
