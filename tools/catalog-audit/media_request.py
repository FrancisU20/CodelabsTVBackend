import ipaddress
import re
import socket
import subprocess
from functools import lru_cache
from threading import BoundedSemaphore
from urllib.parse import parse_qs, urlsplit

MAX_BYTES = 10 * 1024 * 1024
ROOT_KEYS = re.compile(r"token|auth|password|user|username|pass|jwt|session|key|sig|signature|(?:x[-_]?)?api[-_]?key|access[-_]?token|x-amz-.*", re.I)
DOMAIN = re.compile(r"[a-z0-9][a-z0-9.-]*\.[a-z0-9-]+")
HOST_LIMIT = 3
RESTRICTED_STATUSES = frozenset({403, 451})
DISTRIBUTORS = {
    "amg00627-amg00627c30-rakuten-es-3990.playouts.now.amagi.tv",
    "amg00658-amg00658c100-canelatv-international-7939.playouts.now.amagi.tv",
    "amg00658-amg00658c104-canelatv-international-7980.playouts.now.amagi.tv",
    "amg00658-amg00658c108-canelatv-international-7664.playouts.now.amagi.tv",
    "amg00658-amg00658c12-canelatv-international-7977.playouts.now.amagi.tv",
    "amg00658-amg00658c13-canelatv-international-7229.playouts.now.amagi.tv",
    "amg00658-amg00658c49-canelatv-international-7982.playouts.now.amagi.tv",
    "amg00658-amg00658c54-canelatv-international-5364.playouts.now.amagi.tv",
    "amg00658-amg00658c60-canelatv-international-5442.playouts.now.amagi.tv",
    "amg00658-amg00658c9-canelatv-international-7219.playouts.now.amagi.tv",
    "amg00658-amg00658c99-canelatv-international-7218.playouts.now.amagi.tv",
    "amg01602-amg01602c3-canelatv-international-8324.playouts.now.amagi.tv",
}
ECUAVISA_EVENT = "GyPkTVDZSXGhpOvxPK7m2g"
ECUAVISA_ORIGIN = f"https://dai.google.com/linear/hls/event/{ECUAVISA_EVENT}/master.m3u8"
ECUAVISA_PATH = re.compile(f"/linear/hls/pa/event/{ECUAVISA_EVENT}/stream/[a-zA-Z0-9:-]+/master[.]m3u8")


@lru_cache(maxsize=8192)
def slots(host: str) -> BoundedSemaphore:
    return BoundedSemaphore(HOST_LIMIT)


def allowed(address: str, root: bool = False) -> bool:
    target = urlsplit(address)
    host = target.hostname or ""
    if target.scheme not in {"http", "https"} or not DOMAIN.fullmatch(host) or host.endswith(".local"):
        return False
    if target.username is not None or target.fragment or any(ord(char) <= 32 or char in "\\<>" for char in address):
        return False
    default = 443 if target.scheme == "https" else 80
    if target.port is not None and target.port != default and target.port < 1024:
        return False
    return not ((root or target.scheme == "http") and any(ROOT_KEYS.fullmatch(key) for key in parse_qs(target.query, keep_blank_values=True)))


def redirect(source: str, destination: str, status: int) -> bool:
    origin = urlsplit(source)
    target = urlsplit(destination)
    host = target.hostname or ""
    if origin.scheme == "http":
        return (origin.hostname == host and allowed(destination, root=True)
                and (target.scheme == "https" or (target.port or 80) == (origin.port or 80)))
    if target.scheme != "https" or (target.port or 443) != 443 or (origin.port or 443) != 443:
        return False
    if status == 307:
        return (origin.hostname == host and host in DISTRIBUTORS and "?" not in destination
                and target.path.endswith(".ts") and origin.path.startswith("/ts-"))
    if status != 302:
        return False
    if origin.hostname == "jmp2.uk":
        return origin.path.startswith("/plu-") and host == "ipv4.pluto.tv"
    if origin.hostname == "redirector.dps.live":
        return host.endswith(".dps.live")
    if origin.hostname == "dai.google.com":
        return (source == ECUAVISA_ORIGIN and host == origin.hostname and "?" not in destination
                and ECUAVISA_PATH.fullmatch(target.path) is not None)
    return (origin.hostname or "").endswith(".tsv2.amagi.tv") and host.endswith(".amagi.tv")


def retrieve(address: str, limit: int = MAX_BYTES, hops: int = 2) -> tuple[bytes, str]:
    if not allowed(address):
        raise ValueError("policy")
    target = urlsplit(address)
    host = target.hostname or ""
    port = target.port or (443 if target.scheme == "https" else 80)
    resolved = socket.gethostbyname(host)
    endpoint = ipaddress.ip_address(resolved)
    if not endpoint.is_global or endpoint.is_multicast:
        raise ValueError("private")
    params = ["/usr/bin/curl", "-q", "-gs", "--noproxy", "*", "--proto", "=http,https",
              "--max-time", "8", "--connect-timeout", "4", "--max-filesize", str(limit),
              "--resolve", f"{host}:{port}:{resolved}", "-w", r"\n%{http_code}\n%{redirect_url}", "--config", "-"]
    with slots(host):
        transfer = subprocess.run(params, input=f'url = "{address.replace(chr(34), "%22")}"\n'.encode(),
                                  capture_output=True, timeout=12)
    payload, code, location = transfer.stdout.rsplit(b"\n", 2)
    status = int(code)
    if status in RESTRICTED_STATUSES:
        raise ValueError(f"http_{status}")
    if transfer.returncode:
        raise ValueError(f"curl_{transfer.returncode}")
    if status in {301, 302, 303, 307, 308} and hops and redirect(address, location.decode(), status):
        return retrieve(location.decode(), limit, hops - 1)
    if status != 200:
        raise ValueError(f"http_{status}")
    return payload, address
