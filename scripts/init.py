
import copy
import io
import json
import os
import platform
import shutil
import sqlite3
import subprocess
import tarfile
import tempfile
import urllib.error
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, unquote, urljoin, urlparse

from ultron.config import get_ultron_home

# Project paths
PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCHEMA_DIR = PROJECT_ROOT / "schemas"

# User data directory
ULTRON_HOME = get_ultron_home()

DB_PATH = ULTRON_HOME / "db.db"
PREFERENCES_PATH = ULTRON_HOME / "preferences.json"

DIRECTORIES = [
    ULTRON_HOME,
    ULTRON_HOME / "logs",
    ULTRON_HOME / "browser_profile",
    ULTRON_HOME / "downloads",
    ULTRON_HOME / "screenshots",
    ULTRON_HOME / "data",
    ULTRON_HOME / "data" / "resumes",
    ULTRON_HOME / "data" / "resumes" / "original",
    ULTRON_HOME / "data" / "resumes" / "tailored",
    ULTRON_HOME / "facts",
    ULTRON_HOME / "bin",
]

FACTS_DIR = ULTRON_HOME / "facts"
DEFAULT_SKILLS_PATH = PROJECT_ROOT / "src" / "ultron" / "core_engine" / "facts_engine" / "skills.json"
DEFAULT_ABOUT_PATH = PROJECT_ROOT / "src" / "ultron" / "core_engine" / "facts_engine" / "about.json"
FACTS_FILES = {
    FACTS_DIR / "skills.json": json.loads(DEFAULT_SKILLS_PATH.read_text(encoding="utf-8")),
    FACTS_DIR / "projects.json": [],
    FACTS_DIR / "about.json": json.loads(DEFAULT_ABOUT_PATH.read_text(encoding="utf-8")),
}

TECTONIC_RELEASES_URL = "https://github.com/tectonic-typesetting/tectonic"

DEFAULT_PREFERENCES = {
    "version": 1,
    "user_notes": [],
    "general": {
        "theme": "system",
        "language": "en"
    },
    "jobs": {
        "auto_search": True,
        "preferred_locations": ["India", "Remote"],
        "job_types": ["SDE", "Backend", "AI/ML"],
    },
    "browser": {
        "headless": False
    }
}


def create_directories():
    for directory in DIRECTORIES:
        directory.mkdir(parents=True, exist_ok=True)


def create_database():
    with sqlite3.connect(DB_PATH) as conn:
        # Enable foreign key constraints
        conn.execute("PRAGMA foreign_keys = ON")

        schema_files = sorted(SCHEMA_DIR.glob("*.sql"))

        for schema_file in schema_files:
            sql = schema_file.read_text(encoding="utf-8")
            conn.executescript(sql)

        print(f"Database initialized: {DB_PATH}")


def create_preferences():
    if not PREFERENCES_PATH.exists():
        PREFERENCES_PATH.write_text(
            json.dumps(DEFAULT_PREFERENCES, indent=4),
            encoding="utf-8"
        )
        print("Created preferences.json")
    else:
        try:
            preferences = json.loads(PREFERENCES_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            print(f"Could not update preferences.json: {error}")
            return
        if not isinstance(preferences, dict):
            print("Could not update preferences.json: expected a JSON object.")
            return
        changed = _merge_defaults(preferences, DEFAULT_PREFERENCES)
        if changed:
            PREFERENCES_PATH.write_text(json.dumps(preferences, indent=4) + "\n", encoding="utf-8")
            print("Added missing preference defaults")
        else:
            print("Preferences already include all defaults.")


def _merge_defaults(preferences: dict, defaults: dict) -> bool:
    changed = False
    for key, default_value in defaults.items():
        if key not in preferences:
            preferences[key] = copy.deepcopy(default_value)
            changed = True
        elif isinstance(preferences[key], dict) and isinstance(default_value, dict):
            changed = _merge_defaults(preferences[key], default_value) or changed
    return changed


def create_facts_files():
    for path, default_value in FACTS_FILES.items():
        if not path.exists():
            path.write_text(json.dumps(default_value, indent=4) + "\n", encoding="utf-8")
            print(f"Created {path.name}")


def _tectonic_asset_tokens() -> tuple[str, ...]:
    machine = platform.machine().lower()
    architecture = {
        "amd64": "x86_64",
        "arm64": "aarch64",
    }.get(machine, machine)
    system = platform.system().lower()
    if system == "linux":
        return (
            f"{architecture}-unknown-linux-musl",
            f"{architecture}-linux-musl",
            f"{architecture}-unknown-linux-gnu",
            f"{architecture}-linux-gnu",
        )
    if system == "darwin":
        return (f"{architecture}-apple-darwin",)
    raise RuntimeError(f"Tectonic auto-install is not supported on {platform.system()} ({machine}).")


def _select_tectonic_asset(assets: list[dict]) -> dict:
    tokens = _tectonic_asset_tokens()
    for token in tokens:
        for asset in assets:
            name = asset.get("name", "").lower()
            if token in name and name.endswith((".tar.gz", ".tgz")):
                return asset
    raise RuntimeError(f"No Tectonic release asset is available for this platform ({', '.join(tokens)}).")


def _download_tectonic_binary(asset_url: str, destination: Path):
    request = urllib.request.Request(asset_url, headers={"User-Agent": "Ultron setup"})
    with urllib.request.urlopen(request, timeout=120) as response:
        archive_data = response.read()

    with tarfile.open(fileobj=io.BytesIO(archive_data), mode="r:*") as archive:
        binary_member = next(
            (
                member for member in archive.getmembers()
                if member.isfile() and Path(member.name).name == "tectonic"
            ),
            None,
        )
        if binary_member is None:
            raise RuntimeError("The Tectonic release archive did not contain a tectonic executable.")
        source = archive.extractfile(binary_member)
        if source is None:
            raise RuntimeError("Could not read the Tectonic executable from the release archive.")
        with source, destination.open("wb") as target:
            shutil.copyfileobj(source, target)
    destination.chmod(0o755)


class _ReleaseAssetParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            href = dict(attrs).get("href", "")
            if "/releases/download/" in href and href.endswith((".tar.gz", ".tgz")):
                self.links.append(href)


def _latest_tectonic_release_from_page() -> dict:
    request = urllib.request.Request(
        f"{TECTONIC_RELEASES_URL}/releases/latest",
        headers={"User-Agent": "Ultron setup"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        release_url = response.geturl()
    tag = unquote(urlparse(release_url).path.rstrip("/").rsplit("/", 1)[-1])
    if not tag:
        raise RuntimeError("Could not determine the latest Tectonic release tag.")

    expanded_url = f"{TECTONIC_RELEASES_URL}/releases/expanded_assets/{quote(tag, safe='')}"
    request = urllib.request.Request(expanded_url, headers={"User-Agent": "Ultron setup"})
    with urllib.request.urlopen(request, timeout=30) as response:
        parser = _ReleaseAssetParser()
        parser.feed(response.read().decode("utf-8", errors="replace"))

    assets = []
    for link in parser.links:
        asset_url = urljoin("https://github.com", link)
        assets.append({
            "name": unquote(urlparse(asset_url).path.rsplit("/", 1)[-1]),
            "browser_download_url": asset_url,
        })
    return {"tag_name": tag, "assets": assets}


def _latest_tectonic_release() -> dict:
    request = urllib.request.Request(
        "https://api.github.com/repos/tectonic-typesetting/tectonic/releases/latest",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "Ultron setup"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        if error.code not in {403, 429}:
            raise
        return _latest_tectonic_release_from_page()


def _warm_up_tectonic(binary: Path):
    with tempfile.TemporaryDirectory(prefix="ultron-tectonic-setup-") as temporary_dir:
        directory = Path(temporary_dir)
        source = directory / "warmup.tex"
        source.write_text(
            r"\documentclass{article}\begin{document}Ultron\end{document}" + "\n",
            encoding="utf-8",
        )
        result = subprocess.run(
            [str(binary), "--outdir", str(directory), str(source)],
            cwd=directory,
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
        if result.returncode != 0 or not (directory / "warmup.pdf").is_file():
            detail = (result.stderr or result.stdout or "No compiler output was produced.").strip()
            raise RuntimeError(f"Tectonic warm-up compilation failed: {detail[-1000:]}")


def install_tectonic(bin_dir: Path | str | None = None) -> Path | None:
    configured_compiler = os.getenv("ULTRON_LATEX_COMPILER")
    if configured_compiler:
        configured_path = Path(configured_compiler).expanduser()
        if configured_path.is_file() and os.access(configured_path, os.X_OK):
            print(f"Using configured LaTeX compiler: {configured_path}")
            return configured_path

    binary_directory = Path(bin_dir) if bin_dir is not None else ULTRON_HOME / "bin"
    binary = binary_directory / "tectonic"
    if binary.is_file() and os.access(binary, os.X_OK):
        print(f"Tectonic already installed: {binary}")
        return binary

    try:
        binary_directory.mkdir(parents=True, exist_ok=True)
        release = _latest_tectonic_release()
        asset = _select_tectonic_asset(release.get("assets", []))
        _download_tectonic_binary(asset["browser_download_url"], binary)
        print(f"Installed Tectonic {release.get('tag_name', 'latest')} at {binary}")
        try:
            _warm_up_tectonic(binary)
            print("Tectonic package bundle is ready.")
        except (OSError, subprocess.SubprocessError, RuntimeError) as error:
            print(f"Tectonic was installed, but warm-up did not complete: {error}")
            print("Run the compiler again with network access, or install Tectonic manually.")
        return binary
    except (OSError, urllib.error.URLError, json.JSONDecodeError, tarfile.TarError, KeyError, RuntimeError) as error:
        print(f"Could not install Tectonic: {error}")
        print("Install Tectonic manually and set ULTRON_LATEX_COMPILER to its executable path.")
        return None


def report_missing_environment():
    required = (
        "DEEPSEEK_API_KEY",
        "ZOHO_MAIL_URL",
        "ZOHO_ACCOUNTS_URL",
        "ZOHO_REFRESH_TOKEN",
        "ZOHO_CLIENT_ID",
        "ZOHO_CLIENT_SECRET",
    )
    missing = [name for name in required if not os.getenv(name)]
    if missing:
        print("Set these environment variables before using all Ultron features: " + ", ".join(missing))


def initialize():
    create_directories()
    create_database()
    create_preferences()
    create_facts_files()
    install_tectonic()
    report_missing_environment()

    print("\nUltron initialized successfully!")


if __name__ == "__main__":
    initialize()
