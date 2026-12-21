from dataclasses import dataclass


@dataclass
class Sample:
    number: int
    position: int
    checked: str
    accessible: bool = False
    manifest: bool = False
    segment: bool = False
    height: int = 0
    maximum: int = 0
    fps: float = 0
    advertised: float = 0
    bandwidth: int = 0
    observed: int = 0
    codec: str = ""
    sound: str = ""
    languages: str = ""
    start: float = 0
    variants: int = 0
    seconds: float = 0
    failure: str = ""
    score: float | None = None
    reason: str = ""
    marker: str = ""
