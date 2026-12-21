import hashlib
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

SOURCE = "https://iptv-org.github.io/iptv/languages/spa.m3u"
ENTRIES = re.compile(r'^#EXTINF:([^\n]*)\n(?:#[^\n]*\n)*(https?://[^\n]+)', re.M)
IDENTIFIER = re.compile(r'tvg-id="([\w.-]+\.[a-z]{2}@[^\s"@]+)"')
LABEL = re.compile(r'^(?:[^",]|"[^"]*")*,(.*)$')
EXCLUDED = re.compile(r'\b(adult[os]*|xxx|porn\w*|erotic\w*|18\+|sex[oy]?)($|\W)', re.I)


@dataclass(frozen=True)
class Broadcast:
    guide: str
    address: str
    label: str

    @property
    def fingerprint(self) -> str:
        return hashlib.sha256(f"{self.guide}\n{self.address}".encode()).hexdigest()

    @property
    def host(self) -> str:
        return urlsplit(self.address).hostname or ""


def broadcasts(text: str) -> list[Broadcast]:
    clean = text.replace("\r", "")
    pairs = ENTRIES.findall(clean)
    if not clean.startswith("#EXTM3U") or not pairs or len(pairs) != clean.count("#EXTINF:"):
        raise ValueError("invalid_catalog")
    return [Broadcast(identity[1], address.strip(), label[1] if (label := LABEL.fullmatch(metadata)) else identity[1])
            for metadata, address in pairs if (identity := IDENTIFIER.search(metadata))]
