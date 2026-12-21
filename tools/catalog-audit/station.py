from dataclasses import dataclass


@dataclass(frozen=True)
class Station:
    identity: str
    number: int
    name: str
    request: str
    country: str
    group: str
    logo: str
    addresses: list[str]
    origin: str
    approved: bool
