import ipaddress
import re
import socket
import subprocess
from collections.abc import Iterator
from concurrent.futures import Future
from contextlib import contextmanager
from math import isinf
from threading import BoundedSemaphore, Lock, Thread
from urllib.parse import parse_qs, urlsplit
from weakref import WeakValueDictionary

from budget import remaining, require

MAX_BYTES = 10 * 1024 * 1024
ROOT_KEYS = re.compile(r"token|auth|password|user|username|pass|jwt|session|key|sig|signature|(?:x[-_]?)?api[-_]?key|access[-_]?token|x-amz-.*", re.IGNORECASE)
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


WORKERS = 15
TRANSFERS = BoundedSemaphore(WORKERS)
LOOKUPS = BoundedSemaphore(WORKERS)
DOMAINS: WeakValueDictionary[str, BoundedSemaphore] = WeakValueDictionary()
DOMAIN_LOCK = Lock()


def slots(host: str) -> BoundedSemaphore:
    with DOMAIN_LOCK:
        semaphore = DOMAINS.get(host)
        if semaphore is None:
            semaphore = BoundedSemaphore(HOST_LIMIT)
            DOMAINS[host] = semaphore
        return semaphore


@contextmanager
def acquire(semaphore: BoundedSemaphore) -> Iterator[None]:
    timeout = remaining()
    if not semaphore.acquire(timeout=None if isinf(timeout) else timeout):
        require()
        raise TimeoutError
    try:
        yield
    finally:
        semaphore.release()


def resolve(host: str) -> str:
    answer: Future[str] = Future()

    def lookup() -> None:
        try:
            answer.set_result(socket.gethostbyname(host))
        except (OSError, UnicodeError) as failure:
            answer.set_exception(failure)
        finally:
            LOOKUPS.release()

    if not LOOKUPS.acquire(timeout=remaining(4)):
        require()
        raise TimeoutError
    Thread(target=lookup, daemon=True).start()
    try:
        return answer.result(timeout=remaining(4))
    finally:
        require()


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


def transfer(address: str, limit: int, duration: int = 8, retries: int = 0) -> tuple[bytes, int, str, int]:
    target = urlsplit(address)
    host = target.hostname or ""
    port = target.port or (443 if target.scheme == "https" else 80)
    with acquire(slots(host)), acquire(TRANSFERS):
        resolved = resolve(host)
        endpoint = ipaddress.ip_address(resolved)
        if not endpoint.is_global or endpoint.is_multicast:
            raise ValueError("private")
        timeout = remaining(duration * (retries + 1) + 4)
        params = ["/usr/bin/curl", "-q", "-gs", "--noproxy", "*", "--proto", "=http,https",
                  "--max-time", str(min(duration, timeout)), "--connect-timeout", "4", "--max-filesize", str(limit),
                  "--retry", str(retries), "--resolve", f"{host}:{port}:{resolved}",
                  "-w", r"\n%{http_code}\n%{redirect_url}", "--config", "-"]
        try:
            completed = subprocess.run(params, input=f'url = "{address.replace(chr(34), "%22")}"\n'.encode(),
                                       capture_output=True, timeout=timeout, check=False)
        finally:
            require()
    payload, code, location = completed.stdout.rsplit(b"\n", 2)
    if len(payload) > limit:
        raise ValueError("oversized_transfer")
    return payload, int(code), location.decode(), completed.returncode


def retrieve(address: str, limit: int = MAX_BYTES, hops: int = 2) -> tuple[bytes, str]:
    if not allowed(address):
        raise ValueError("policy")
    payload, status, location, error = transfer(address, limit)
    if status in RESTRICTED_STATUSES:
        raise ValueError(f"http_{status}")
    if error:
        raise ValueError(f"curl_{error}")
    if status in {301, 302, 303, 307, 308} and hops and redirect(address, location, status):
        return retrieve(location, limit, hops - 1)
    if status != 200:
        raise ValueError(f"http_{status}")
    return payload, address
