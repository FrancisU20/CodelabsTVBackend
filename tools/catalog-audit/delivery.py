import subprocess
from hashlib import sha256
from pathlib import Path

from publication import PUBLIC_REPORT, parse, playlist_name

APPLICATION_ID = "com.codelabs.tv"
DESTINATION = f"/sdcard/Android/data/{APPLICATION_ID}/files"
REMOTE = f"{DESTINATION}/{PUBLIC_REPORT}"


def receipt(serial: str, version: str) -> str:
    target = sha256(f"{APPLICATION_ID}\n{serial}".encode()).hexdigest()
    return f"{target} {version}"


def run(arguments: list[str]) -> str:
    output = subprocess.run(arguments, capture_output=True, timeout=40, check=True).stdout.decode("utf-8")
    return output if arguments[-2] == "cat" else output.strip()


def device(adb: str, serial: str) -> str | None:
    entries = run([adb, "devices"]).splitlines()
    names = [line.split("\t")[0] for line in entries if line.endswith("\tdevice")]
    candidates = [name for name in names if name == serial or name.startswith(f"adb-{serial}-")]
    return next((name for name in candidates if run([adb, "-s", name, "shell", "getprop", "ro.serialno"]) == serial), None)


def upload(command: list[str], source: Path, destination: str, check_existing: bool) -> None:
    if check_existing:
        checksum = run([*command, "shell", f"if [ -f {destination} ]; then sha256sum {destination}; fi"])
        if checksum.partition(" ")[0] == sha256(source.read_bytes()).hexdigest():
            return
    staging = destination + ".part"
    run([*command, "push", str(source), staging])
    run([*command, "shell", "mv", staging, destination])
    if run([*command, "shell", "cat", destination]) != source.read_bytes().decode("utf-8"):
        raise ValueError("incomplete_delivery")


def deliver(adb: str, serial: str, report: Path, check_existing: bool = False) -> bool:
    target = device(adb, serial)
    if target is None:
        return False
    command = [adb, "-s", target]
    if not run([*command, "shell", "pm", "path", APPLICATION_ID]).startswith("package:"):
        return False
    run([*command, "shell", "mkdir", "-p", DESTINATION])
    payload = report.read_bytes()
    if payload.startswith(b"LIQUIDTV1 "):
        stamp, _keys = parse(payload)
        playlist = report.parent / playlist_name(stamp)
        if playlist.is_file():
            upload(command, playlist, f"{DESTINATION}/{playlist.name}", check_existing)
    upload(command, report, REMOTE, check_existing)
    return True
