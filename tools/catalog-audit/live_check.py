import io
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextvars import copy_context
from datetime import UTC, datetime
from pathlib import Path
from threading import BoundedSemaphore

import av
import m3u8

from broadcast import EXCLUDED, Broadcast
from media_request import WORKERS, acquire, allowed, retrieve
from sample import Sample

MANIFEST_LIMIT = 1024 * 1024
MEASUREMENTS = BoundedSemaphore(WORKERS)
VIDEO_CODECS = {"h264", "hevc", "mpeg2video", "vp9", "av1"}
AUDIO_CODECS = {"aac", "mp3", "ac3", "eac3", "opus", "mp2"}
av.logging.set_level(av.logging.PANIC)


def playlist(address: str) -> m3u8.M3U8:
    payload, final = retrieve(address, MANIFEST_LIMIT)
    if not payload.lstrip().startswith(b"#EXTM3U"):
        raise ValueError("non_hls")
    parsed = m3u8.loads(payload.decode("utf-8-sig"), uri=final)
    if any(key and key.method != "NONE" for key in parsed.keys):
        raise ValueError("protected")
    return parsed


def preferred(master: m3u8.M3U8) -> m3u8.Playlist:
    variants = [variant for variant in master.playlists
                if (variant.stream_info.resolution or (0, 0))[1] <= 1080]
    if not variants:
        raise ValueError("no_variant")
    return min(variants, key=lambda variant: (abs((variant.stream_info.resolution or (0, 480))[1] - 480),
                                               variant.stream_info.bandwidth or 0))


def selected_media(master: m3u8.M3U8, variant: m3u8.Playlist | None, secure: bool) -> m3u8.M3U8:
    if not variant:
        return master
    if secure and not variant.absolute_uri.startswith("https://"):
        raise ValueError("downgrade")
    return playlist(variant.absolute_uri)


def live_part(source: m3u8.M3U8, secure: bool) -> m3u8.Segment:
    if source.media_sequence < 0 or not source.segments or source.is_endlist:
        raise ValueError("not_live")
    part = source.segments[-2] if len(source.segments) > 1 else source.segments[-1]
    if part.byterange or part.gap_tag:
        raise ValueError("unsupported_segment")
    paths = (resource.absolute_uri for segment in source.segments
             for resource in (segment, segment.init_section) if resource)
    if secure and not all(path.startswith("https://") for path in paths):
        raise ValueError("downgrade")
    return part


def segment(source: m3u8.M3U8, secure: bool) -> bytes:
    return download_part(live_part(source, secure))


def download_part(part: m3u8.Segment) -> bytes:
    header = retrieve(part.init_section.absolute_uri)[0] if part.init_section else b""
    return header + retrieve(part.absolute_uri)[0]


def codec(payload: bytes, kind: str, sample: Sample) -> str:
    container = "mov" if payload[4:8] in {b"ftyp", b"styp", b"moov"} else "mpegts"
    if kind == "audio" and payload.startswith((b"\xff", b"ID3")):
        container = "aac"
    with av.open(io.BytesIO(payload), format=container, options={"protocol_whitelist": "pipe"}) as stream:
        tracks = stream.streams.video if kind == "video" else stream.streams.audio
        if not tracks:
            return ""
        track = tracks[0]
        track.codec_context.thread_count = 1
        frames = stream.decode(track)
        first = next(frames, None)
        if not first or next(frames, None) is None:
            return ""
        if kind == "video":
            sample.height = first.height
        return track.codec_context.name


def examine(channel: Broadcast, sample: Sample, marker_only: bool) -> None:
    if EXCLUDED.search(channel.label) or not allowed(channel.address, root=True):
        raise ValueError("excluded")
    master = playlist(channel.address)
    sample.manifest = True
    variant = preferred(master) if master.is_variant else None
    secure = channel.address.startswith("https://")
    media = selected_media(master, variant, secure)
    part = live_part(media, secure)
    sample.marker = str(media.media_sequence + len(media.segments) - 1)
    if marker_only:
        return
    payload = download_part(part)
    sample.segment = True
    sample.codec = codec(payload, "video", sample)
    if sample.codec not in VIDEO_CODECS or sample.height <= 0:
        raise ValueError("no_video")
    sample.sound = codec(payload, "audio", sample)
    if not sample.sound and variant:
        alternate = next((track for track in master.media if track.type == "AUDIO" and track.uri
                          and track.group_id == variant.stream_info.audio), None)
        if alternate:
            if secure and not alternate.absolute_uri.startswith("https://"):
                raise ValueError("downgrade")
            sample.sound = codec(segment(playlist(alternate.absolute_uri), secure), "audio", sample)
    if sample.sound not in AUDIO_CODECS:
        raise ValueError("no_audio")


def measure(channel: Broadcast, marker_only: bool = False) -> Sample:
    start = time.monotonic()
    sample = Sample(0, 0, datetime.now(UTC).isoformat(timespec="seconds"))
    try:
        with acquire(MEASUREMENTS):
            examine(channel, sample, marker_only)
    except av.FFmpegError as failure:
        sample.failure = type(failure).__name__
    except ValueError as failure:
        reason = str(failure)
        sample.failure = reason if re.fullmatch("[a-z_0-9]{1,32}", reason) else "format"
    except (OSError, subprocess.TimeoutExpired, AttributeError, TypeError, KeyError, IndexError, OverflowError) as failure:
        sample.failure = type(failure).__name__
    sample.start = round(time.monotonic() - start, 2)
    return sample


def audit(channels: list[Broadcast], path: Path, workers: int = WORKERS, marker_only: bool = False) -> dict[str, Sample]:
    with ThreadPoolExecutor(max_workers=min(workers, WORKERS)) as pool, path.open("w", encoding="utf-8") as ledger:
        jobs = {pool.submit(copy_context().run, measure, channel, marker_only): channel for channel in channels}

        def record(station: Broadcast, sample: Sample) -> Sample:
            fields = (station.guide, station.fingerprint, sample.failure or "ok", sample.codec,
                      sample.sound, str(sample.height), str(sample.start), sample.checked)
            print("\t".join(fields), file=ledger, flush=True)
            return sample

        return {jobs[job].fingerprint: record(jobs[job], job.result()) for job in as_completed(jobs)}
