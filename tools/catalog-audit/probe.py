import gzip
import io
import ipaddress
import json
import socket
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import av
import m3u8

from sample import Sample
from station import Station

MAX_BYTES = 12 * 1024 * 1024
ZONE = ZoneInfo("America/Guayaquil")


def retrieve(address: str, trusted: str, redirects: int = 1) -> bytes:
    target = urlsplit(address)
    if target.scheme != "https" or target.username or not target.hostname or target.fragment:
        raise ValueError("Destino no permitido")
    host = target.hostname
    partners = {
        "dai.google.com": {"jireh-hls-live-video.dpsgo.com"},
        "ddycmnicl95kp.cloudfront.net": {"d1s0xejtks5gkx.cloudfront.net", "d3gvt0njrn7imx.cloudfront.net"}
    }
    if host != trusted and host not in partners.get(trusted, set()):
        raise ValueError("CDN pendiente de revisión")
    port = target.port or 443
    resolved = socket.gethostbyname(host)
    if not ipaddress.ip_address(resolved).is_global:
        raise ValueError("Red no pública")
    params = ["curl", "-s", "--noproxy", "*", "--max-time", "9", "--retry", "1", "--max-filesize", str(MAX_BYTES),
              "--resolve", f"{host}:{port}:{resolved}", "-w", r"\n%{http_code}\n%{redirect_url}", address]
    transfer = subprocess.run(params, capture_output=True, timeout=22)
    payload, status, location = transfer.stdout.rsplit(b"\n", 2)
    if redirects and status in (b"302", b"307") and urlsplit(location.decode()).hostname == host:
        return retrieve(location.decode(), trusted, redirects - 1)
    if transfer.returncode or status != b"200":
        raise ValueError(f"HTTP {status.decode()} · curl {transfer.returncode}")
    if payload.startswith(bytes.fromhex("1f8b")):
        with gzip.GzipFile(fileobj=io.BytesIO(payload)) as compressed:
            return compressed.read(MAX_BYTES)
    return payload


def quality(variant: m3u8.Playlist, sport: bool) -> tuple[int, int, int]:
    details = variant.stream_info
    height = (details.resolution or (0, 0))[1]
    smooth = sport and height >= 720 and (details.frame_rate or 0) >= 49
    return int(smooth), height, details.bandwidth or 0


def manifest(address: str, sample: Sample, sport: bool) -> m3u8.M3U8:
    host = urlsplit(address).hostname
    content = retrieve(address, host)
    sample.accessible = True
    if not content.startswith(b"#EXTM3U"):
        raise ValueError("Sin HLS")
    master = m3u8.loads(content.decode(), uri=address)
    sample.manifest = True
    sample.languages = ",".join(sorted({track.language for track in master.media
                                        if track.type == "AUDIO" and track.language}))
    sample.variants = len(master.playlists)
    if not master.is_variant:
        return master
    sample.maximum = max(quality(variant, sport)[1] for variant in master.playlists)
    compatible = [variant for variant in master.playlists if quality(variant, sport)[1] <= 1080]
    if not compatible:
        raise ValueError("Solo UHD")
    best = max(compatible, key=lambda variant: quality(variant, sport))
    sample.bandwidth = best.stream_info.bandwidth or 0
    sample.advertised = best.stream_info.frame_rate or 0
    return m3u8.loads(retrieve(best.absolute_uri, host).decode(), uri=best.absolute_uri)


def decode(segment: bytes, sample: Sample, start: float) -> None:
    with av.open(io.BytesIO(segment), format="mpegts", options={"protocol_whitelist": "pipe"}) as stream:
        video = next(iter(stream.streams.video), None)
        if not video:
            raise ValueError("Sin pista de video")
        frames = stream.decode(video)
        first = next(frames, None)
        if not first:
            raise ValueError("Sin cuadro decodificado")
        sample.start = round(time.monotonic() - start, 2)
        sample.height = first.height
        sample.codec = video.codec_context.name
        times = [frame.time for frame in frames if frame.time is not None]
        if times and first.time is not None and times[-1] > first.time:
            sample.seconds = round(times[-1] - first.time, 2)
            sample.fps = round(len(times) / (times[-1] - first.time), 2)
    with av.open(io.BytesIO(segment), format="mpegts") as stream:
        sound = next(iter(stream.streams.audio), None)
        if sound and next(stream.decode(sound), None):
            sample.sound = sound.codec_context.name
            sample.languages = sample.languages or sound.metadata.get("language", "")


def measure(station: Station, position: int) -> Sample:
    sample = Sample(station.number, position, datetime.now(ZONE).isoformat(timespec="seconds"))
    address = station.addresses[position]
    start = time.monotonic()
    try:
        if not station.approved or not station.origin or urlsplit(address).query:
            raise ValueError("Sin autorización directa")
        playlist = manifest(address, sample, "Deportes" in station.group)
        if any(key and key.method != "NONE" for key in playlist.keys):
            raise ValueError("Protección activa")
        if not playlist.segments or playlist.is_endlist:
            raise ValueError("Sin emisión lineal")
        segment = playlist.segments[-2] if len(playlist.segments) >= 2 else playlist.segments[-1]
        payload = retrieve(segment.absolute_uri, urlsplit(address).hostname)
        sample.segment = True
        sample.observed = round(len(payload) * 8 / segment.duration) if segment.duration else 0
        decode(payload, sample, start)
    except (OSError, ValueError, subprocess.TimeoutExpired, av.FFmpegError) as failure:
        sample.failure = str(failure) if type(failure) is ValueError else type(failure).__name__
    return sample


def audit(stations: list[Station], path: Path) -> list[Sample]:
    jobs = [(station, position) for station in stations if station.approved
            for position in range(len(station.addresses))]
    with ThreadPoolExecutor(max_workers=2) as workers:
        samples = list(workers.map(lambda job: measure(*job), jobs))
    path.write_text(json.dumps(list(map(asdict, samples)), indent=2, ensure_ascii=False))
    return samples
