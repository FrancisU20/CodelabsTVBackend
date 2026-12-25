import hashlib
import re
import unicodedata
from dataclasses import dataclass
from urllib.parse import urlsplit

from media_request import allowed

SOURCE = "https://iptv-org.github.io/iptv/languages/spa.m3u"
MAX_CATALOG = 16 * 1024 * 1024
MAX_LINE = 8_192
ENTRIES = re.compile(r'^#EXTINF:([^\n]*)\n(?:#(?!EXTINF:)[^\n]*\n)*(https?://[^\n]+)', re.MULTILINE)
IDENTIFIER = re.compile(r'[A-Za-z0-9_.-]+\.[a-zA-Z]{2}@[^\s"@|\\]+')
UNDECODED = re.compile(r"[\udc80-\udcff]")
LABEL = re.compile(r"""^((?:[^"',\\]|\\.|"(?:[^"\\]++|\\.)*+"|'[^']*')*),(.*)$""")
ATTRIBUTE = re.compile(r"""([\w-]+)\s*=\s*(?:"((?:[^"\\]++|\\.)*+)"|'([^']*)'|([^\s,]+))""")
EXCLUDED = re.compile(r'\b(adult[os]*|xxx|porn\w*|erotic\w*|18\+|sex[oy]?)($|\W)', re.IGNORECASE)


@dataclass(frozen=True)
class Broadcast:
    guide: str
    address: str
    label: str
    metadata: str = ""

    @property
    def fingerprint(self) -> str:
        return hashlib.sha256(f"{self.guide}\n{self.address}".encode()).hexdigest()

    @property
    def host(self) -> str:
        return urlsplit(self.address).hostname or ""

    def entry(self) -> str:
        metadata = self.metadata or f'-1 tvg-id="{self.guide}",{self.label}'
        return f"#EXTINF:{metadata}\n{self.address}\n"


def encoded_units(line: str) -> int:
    return len(line.encode("utf-16-le")) // 2


def candidate(metadata: str, address: str) -> Broadcast | None:
    if UNDECODED.search(metadata + address):
        return None
    if max(map(encoded_units, (f"#EXTINF:{metadata}", address))) > MAX_LINE:
        return None
    label = LABEL.fullmatch(metadata)
    if not label:
        return None
    fields = {field[1].lower(): "".join(filter(None, field.groups()[1:])).strip()
              for field in ATTRIBUTE.finditer(label[1])}
    guide = fields.get("tvg-id", "")
    if not IDENTIFIER.fullmatch(guide) or any(unicodedata.category(char).startswith("C") for char in guide):
        return None
    name = label[2].strip() or fields.get("tvg-name") or guide
    if EXCLUDED.search(f"{name} {fields.get('group-title', '')} {guide}"):
        return None
    if any(char.isspace() or unicodedata.category(char) == "Cc" for char in address):
        return None
    try:
        if not allowed(address, root=True):
            return None
    except ValueError:
        return None
    return Broadcast(guide, address, name, metadata)


def broadcasts(text: str) -> list[Broadcast]:
    clean = text.replace("\r\n", "\n").replace("\r", "\n")
    pairs = ENTRIES.findall(clean)
    if not clean.startswith("#EXTM3U") or not pairs:
        raise ValueError("invalid_catalog")
    return [channel for metadata, address in pairs if (channel := candidate(metadata, address.strip()))]


def catalog_entries(payload: bytes) -> dict[str, Broadcast]:
    if len(payload) > MAX_CATALOG:
        raise ValueError("oversized_catalog")
    entries = {channel.fingerprint: channel for channel in broadcasts(payload.decode("utf-8-sig", errors="surrogateescape"))}
    if not entries:
        raise ValueError("empty_catalog")
    return entries


def render(entries: dict[str, Broadcast], accepted: set[str]) -> bytes:
    body = "".join(channel.entry() for key, channel in entries.items() if key in accepted)
    payload = ("#EXTM3U\n" + body).encode()
    if catalog_entries(payload).keys() != accepted:
        raise ValueError("incomplete_catalog")
    return payload
