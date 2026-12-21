import subprocess
from hashlib import sha256
from pathlib import Path

APPLICATION_ID = "com.codelabs.tv"
DESTINATION = f"/sdcard/Android/data/{APPLICATION_ID}/files"
REMOTE = f"{DESTINATION}/liquid-verified.txt"
STAGING = REMOTE + ".part"


def receipt(serial: str, version: str) -> str:
    target = sha256(f"{APPLICATION_ID}\n{serial}".encode()).hexdigest()
    return f"{target} {version}"


def run(arguments: list[str]) -> str:
    return subprocess.run(arguments, capture_output=True, timeout=40, check=True, text=True).stdout.strip()


def device(adb: str, serial: str) -> str | None:
    entries = run([adb, "devices"]).splitlines()
    names = [line.split("\t")[0] for line in entries if line.endswith("\tdevice")]
    candidates = [name for name in names if name == serial or name.startswith(f"adb-{serial}-")]
    return next((name for name in candidates if run([adb, "-s", name, "shell", "getprop", "ro.serialno"]) == serial), None)


def deliver(adb: str, serial: str, report: Path) -> bool:
    target = device(adb, serial)
    if target is None:
        return False
    command = [adb, "-s", target]
    if not run([*command, "shell", "pm", "path", APPLICATION_ID]).startswith("package:"):
        return False
    run([*command, "shell", "mkdir", "-p", DESTINATION])
    run([*command, "push", str(report), STAGING])
    run([*command, "shell", "mv", STAGING, REMOTE])
    if run([*command, "shell", "cat", REMOTE]) != report.read_text().strip():
        raise ValueError("incomplete_delivery")
    return True
