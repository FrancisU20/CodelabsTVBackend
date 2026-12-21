import base64
import hashlib
import json
import os
from dataclasses import dataclass
from datetime import datetime, timedelta

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

LIFETIME = timedelta(days=365)
NONCE_BYTES = 12
KEY_BITS = 2048
CLOUDFRONT_ENCODING = bytes.maketrans(b"+/=", b"-~_")


def encoded(content: bytes) -> str:
    return base64.b64encode(content).translate(CLOUDFRONT_ENCODING).decode("ascii")


def device_key(der: bytes) -> rsa.RSAPublicKey:
    public = serialization.load_der_public_key(der)
    if not isinstance(public, rsa.RSAPublicKey) or public.key_size != KEY_BITS or public.public_numbers().e != 65537:
        raise ValueError("invalid_device_key")
    canonical = public.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    if canonical != der:
        raise ValueError("invalid_device_encoding")
    return public


@dataclass(frozen=True)
class DeviceAccess:
    domain: str
    key_id: str
    signer: rsa.RSAPrivateKey

    def cookie(self, issued: datetime) -> bytes:
        expiration = int((issued + LIFETIME).timestamp())
        resource = f"https://{self.domain}/catalog/daily/*"
        statement = {"Resource": resource, "Condition": {"DateLessThan": {"AWS:EpochTime": expiration}}}
        policy = json.dumps({"Statement": [statement]}, separators=(",", ":")).encode()
        signature = self.signer.sign(policy, padding.PKCS1v15(), hashes.SHA256())
        return json.dumps({"policy": encoded(policy), "signature": encoded(signature), "keyId": self.key_id}).encode()

    def seal(self, der: bytes, issued: datetime) -> bytes:
        public = device_key(der)
        secret = AESGCM.generate_key(bit_length=256)
        nonce = os.urandom(NONCE_BYTES)
        scheme = padding.OAEP(mgf=padding.MGF1(hashes.SHA1()), algorithm=hashes.SHA256(), label=None)
        wrapped = public.encrypt(secret, scheme)
        identifier = hashlib.sha256(der).hexdigest().encode("ascii")
        return wrapped + nonce + AESGCM(secret).encrypt(nonce, self.cookie(issued), identifier)
