import json
from collections import deque
from functools import partial
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit

from delivery import APPLICATION_ID
from directories import ROOT
from sample import Sample
from station import Station

WEIGHTS: dict[str, list[int]] = json.loads((ROOT / "weights.json").read_text())
EXPORT = ROOT / "generated"
SPANISH = {"spa", "es", "es-419", "es-ec", "es-mx", "es-co", "es-ar", "es-es", "spanish", "español", "latino", "latam", "castellano"}


def reviewed() -> list[Station]:
    stations = [Station(**record) for record in json.loads((ROOT / "reviewed.json").read_text())]
    approved = [station for station in stations if station.approved and station.origin]
    assert len({station.number for station in approved}) == len({station.identity for station in approved}) == len(approved)
    addresses = [address for station in approved for address in station.addresses]
    assert len(addresses) == len(set(addresses))
    if not all(safe(address) for address in addresses + [station.logo for station in approved if station.logo]):
        raise ValueError("Revisar el registro público de orígenes")
    return approved


def safe(address: str) -> bool:
    target = urlsplit(address)
    return bool(target.scheme == "https" and target.hostname and not
                (target.username or target.password or target.query not in ("", "width=160&updatedTime=0&dt=Web") or target.fragment))


def spanish(sample: Sample) -> bool:
    return bool(SPANISH.intersection(sample.languages.lower().split(",")))


def evaluate(station: Station, sample: Sample) -> None:
    if not station.approved or sample.failure or not (sample.height and sample.sound and sample.fps and sample.seconds):
        sample.reason = sample.failure or "Medición insuficiente"
        return
    sport = "Deportes" in station.group
    weights = WEIGHTS["sport" if sport else "standard"]
    region = {"EC": 1, "ES": 0.6}.get(station.country, 0.85)
    language = region * (1 if spanish(sample) else 0.65)
    quality = min(1, sample.height / 1080)
    stability = min(1, sample.seconds / 6)
    speed = min(1, sample.fps / (60 if sport else 30))
    startup = max(0, 1 - sample.start / 10)
    grades = [language, quality, stability, speed, startup, 1]
    assert len(weights) == len(grades) and sum(weights) == 100 and min(weights) >= 0
    points = [weight * grade for weight, grade in zip(weights, grades, strict=True)]
    sample.score = round(sum(points), 1)
    sample.reason = " / ".join(f"{point:.1f}" for point in points)


def ranked(station: Station, samples: list[Sample]) -> list[Sample]:
    relevant = [sample for sample in samples if sample.number == station.number]
    deque(map(partial(evaluate, station), relevant), maxlen=0)
    eligible = [sample for sample in relevant if sample.score is not None and sample.height <= 1080]
    return sorted(eligible, key=lambda sample: sample.score or 0, reverse=True)[:3]


def literal(value: str) -> str:
    return json.dumps(value, ensure_ascii=False).replace("$", "\\$")


def channel(station: Station, choices: list[Sample]) -> str:
    addresses = [station.addresses[sample.position] for sample in choices]
    arguments = [literal(station.identity), str(station.number), literal(station.name), literal(addresses[0]),
                 literal(station.country), '"es"', literal(station.group), literal(station.logo)]
    if len(addresses) > 1:
        arguments.append("listOf(" + ", ".join(map(literal, addresses[1:])) + ")")
    return "        Channel(\n            " + ", ".join(arguments[:3]) + ",\n            " + arguments[3] + ",\n            " + ", ".join(arguments[4:]) + "\n        )"


def generate(stations: list[Station], samples: list[Sample], destination: Path = EXPORT) -> None:
    selected = [(station, ranked(station, samples)) for station in stations]
    if not all(choices for station, choices in selected):
        raise ValueError("Precarga previa conservada. Hay señales sin medición completa")
    rows = ",\n".join(channel(station, choices) for station, choices in selected)
    version = sha256(rows.encode()).hexdigest()[:16]
    code = (f'package {APPLICATION_ID}.data\n\ninternal object CatalogSeed {{\n'
            f'    const val version = "{version}"\n    val channels = listOf(\n{rows}\n    )\n}}\n')
    destination.mkdir(parents=True, exist_ok=True)
    (destination / "CatalogSeed.kt").write_text(code, encoding="utf-8")
    priority = sorted((station for station in stations if station.request),
                      key=lambda station: (station.country != "EC", station.number != 10, station.number))
    (destination / "selection.txt").write_text("".join(station.name + "\n" for station in priority))
