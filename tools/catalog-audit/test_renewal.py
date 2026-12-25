import base64
import hashlib
import io
import json
import unittest
from contextlib import redirect_stdout
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

from botocore.exceptions import ClientError
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from device_access import DeviceAccess
from renewal import Renewal, enrolled


def decode(value: str) -> bytes:
    return base64.b64decode(value.translate(str.maketrans("-~_", "+/=")), validate=True)


class RenewalTest(unittest.TestCase):
    def setUp(self) -> None:
        self.signer = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.television = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.device = self.television.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        self.access = DeviceAccess("example.org", "reader", self.signer)
        self.issued = datetime(2026, 12, 21, tzinfo=UTC)

    def test_seal_registered_device_decrypts_only_signed_daily_access(self) -> None:
        packet = self.access.seal(self.device, self.issued)
        scheme = padding.OAEP(mgf=padding.MGF1(hashes.SHA1()), algorithm=hashes.SHA256(), label=None)
        cipher = AESGCM(self.television.decrypt(packet[:256], scheme))
        bound = hashlib.sha256(self.device).hexdigest().encode()
        with self.assertRaises(InvalidTag):
            cipher.decrypt(packet[256:268], packet[268:], b"other-device")
        credential = json.loads(cipher.decrypt(packet[256:268], packet[268:], bound))
        policy = decode(credential["policy"])
        self.signer.public_key().verify(decode(credential["signature"]), policy, padding.PKCS1v15(), hashes.SHA256())
        self.assertEqual("reader", credential["keyId"])
        self.assertEqual({"Statement": [{
            "Resource": "https://example.org/catalog/daily/*",
            "Condition": {"DateLessThan": {"AWS:EpochTime": int((self.issued + timedelta(days=365)).timestamp())}},
        }]}, json.loads(policy))

    def test_publish_existing_envelope_only_advances_conditionally(self) -> None:
        client = Mock()
        collision = ClientError({"Error": {"Code": "PreconditionFailed"}}, "PutObject")
        client.put_object.side_effect = [collision, collision, None]
        client.head_object.return_value = {"Metadata": {"issued": "2026-12-21"}, "ETag": "prior"}
        self.assertFalse(Renewal(client, "bucket", self.access, self.issued).publish(self.device))
        self.assertTrue(Renewal(client, "bucket", self.access, self.issued + timedelta(days=1)).publish(self.device))
        self.assertEqual("prior", client.put_object.call_args.kwargs["IfMatch"])

    def test_run_rejected_devices_still_renews_the_others_and_reports_causes(self) -> None:
        client = Mock()
        other = rsa.generate_private_key(public_exponent=65537, key_size=2048).public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        valid = [base64.b64encode(entry).decode() for entry in (other, self.device)]
        client.get_object.return_value = {"Body": io.BytesIO(json.dumps(["abc", *valid]).encode())}
        denied = ClientError({"Error": {"Code": "AccessDenied"}}, "PutObject")
        client.put_object.side_effect = [denied, None]
        output = io.StringIO()
        with redirect_stdout(output), self.assertRaisesRegex(ValueError, "rejected_devices"):
            Renewal(client, "bucket", self.access, self.issued).run()
        self.assertEqual({"Error": 1, "AccessDenied": 1, "written": 1}, json.loads(output.getvalue())["outcomes"])

    def test_enrolled_duplicate_device_rejects_registration(self) -> None:
        encoded = base64.b64encode(self.device).decode()
        with self.assertRaisesRegex(ValueError, "duplicate_device"):
            enrolled(json.dumps([encoded, encoded]).encode())
