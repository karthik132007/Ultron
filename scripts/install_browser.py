"""Install full Chrome for Testing and optionally run Ultron with it."""

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.request import urlopen


def stable_version() -> str:
    index = "https://googlechromelabs.github.io/chrome-for-testing/last-known-good-versions.json"
    with urlopen(index, timeout=60) as response:
        return json.load(response)["channels"]["Stable"]["version"]


def install(destination: Path, version: str) -> Path:
    asset = {"x86_64": "linux64", "aarch64": "linux-arm64"}.get(platform.machine())
    if not sys.platform.startswith("linux") or not asset:
        raise SystemExit("The installer supports Linux x86-64 and ARM64.")

    executable = destination / "chrome"
    if executable.is_file():
        installed = subprocess.check_output([executable, "--version"], text=True)
        if installed.strip().endswith(f" {version}"):
            return executable
        raise SystemExit(f"Choose a new browser directory for version {version}.")

    destination.parent.mkdir(parents=True, exist_ok=True)
    url = f"https://storage.googleapis.com/chrome-for-testing-public/{version}/{asset}/chrome-{asset}.zip"
    with tempfile.TemporaryDirectory(dir=destination.parent) as temporary:
        archive = Path(temporary) / "chrome.zip"
        with urlopen(url, timeout=120) as response, archive.open("wb") as output:
            shutil.copyfileobj(response, output)
        subprocess.run(["unzip", "-q", str(archive), "-d", temporary], check=True)
        extracted = Path(temporary) / f"chrome-{asset}"
        subprocess.run([extracted / "chrome", "--version"], check=True)
        extracted.rename(destination)
    return executable


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destination", type=Path)
    parser.add_argument("--version", help="Four-part Chrome version, defaults to Stable")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()

    version = args.version or stable_version()
    if not re.fullmatch(r"\d+\.\d+\.\d+\.\d+", version):
        parser.error("Chrome version must have four numeric components")
    # Keep this build-time script independent of the ultron package, which is
    # copied into the image only after browser installation.
    data_home = Path(os.getenv("ULTRON_DATA_DIR") or Path.home() / ".ultron").expanduser()
    default = data_home / "browsers" / "chrome-for-testing" / version
    executable = install((args.destination or default).expanduser().resolve(), version)
    command = args.command
    if command[:1] == ["--"]:
        command = command[1:]
    if command:
        environment = {
            **os.environ,
            "ULTRON_BROWSER_CHANNEL": "",
            "ULTRON_BROWSER_EXECUTABLE": str(executable),
        }
        os.execvpe(command[0], command, environment)
    print(executable)


if __name__ == "__main__":
    main()
