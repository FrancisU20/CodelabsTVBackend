import json
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIRECTORIES: dict[str, str] = json.loads((ROOT / "directories.json").read_text())
METADATA = {"channels", "feeds", "logos"}


def download(folder: Path, label: str) -> str:
    target = folder / (label + (".json" if label in METADATA else ".m3u"))
    destination = target.with_suffix(".part")
    command = ["curl", "-sL", "--proto", "=https", "--max-time", "40", "--retry", "1",
               "--max-redirs", "3", "--max-filesize", "50000000", "-o", str(destination),
               "-w", "%{http_code}", DIRECTORIES[label]]
    transfer = subprocess.run(command, capture_output=True, text=True, timeout=100, check=False)
    if transfer.returncode or transfer.stdout != "200":
        return f"{label} HTTP {transfer.stdout} · curl {transfer.returncode}"
    content = destination.read_text(encoding="utf-8-sig", errors="replace")
    if label in METADATA:
        if not isinstance(json.loads(content), list):
            return f"{label} JSON inválido"
    elif not re.search(r"(?m)^#EXTINF:", content):
        return f"{label} sin entradas M3U"
    destination.replace(target)
    return f"{label} OK"


def fetch(folder: Path) -> None:
    folder.mkdir(exist_ok=True, parents=True)
    with ThreadPoolExecutor(max_workers=3) as workers:
        checks = list(workers.map(lambda label: download(folder, label), DIRECTORIES))
    (folder / "downloads.txt").write_text("\n".join(checks) + "\n")
    print("\n".join(checks))
