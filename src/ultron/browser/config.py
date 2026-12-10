"""Configuration for the Ultron browser engine.

The defaults are chosen so that a profile (cookies, localStorage, saved
passwords) is persisted between runs.  The user logs in once, manually, and
every later agent run reuses that profile.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

_PACKAGE_DIR = Path(__file__).resolve().parent
_DEFAULT_HOME = Path.home() / ".ultron"

DEFAULT_WHITELIST_PATH = _PACKAGE_DIR / "whitelist.json"
DEFAULT_USER_DATA_DIR = _DEFAULT_HOME / "browser_profile"
DEFAULT_DOWNLOADS_DIR = _DEFAULT_HOME / "downloads"
DEFAULT_SCREENSHOTS_DIR = _DEFAULT_HOME / "screenshots"


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "y", "on"}


def _env_path(name: str, default: Path) -> Path:
    raw = os.getenv(name)
    return Path(raw).expanduser() if raw else default


@dataclass(slots=True)
class BrowserConfig:
    """Everything the browser manager needs to launch a browser.

    Attributes:
        headless: Run without a visible window.  Set to ``False`` while
            logging in for the first time.
        user_data_dir: Persistent Chromium profile directory.  Keeping this
            stable is what makes logins survive between agent runs.
        channel: ``"chrome"`` launches installed Google Chrome. By default,
            Playwright launches full Chromium using the ``"chromium"`` channel.
        executable_path: Explicit browser binary (alternative to ``channel``).
        viewport: Browser window size.
        locale / timezone_id: Locale hints sent to sites.
        user_agent: Optional override.
        default_timeout_ms: Default timeout for locator actions.
        navigation_timeout_ms: Default timeout for page navigation.
        slow_mo_ms: Artificial delay between Playwright actions, useful for
            debugging a flow visually.
        whitelist_path: JSON file with allowed domains.
        enforce_whitelist: When ``False`` the agent may navigate anywhere.
        accept_dialogs: Automatically accept JS alert/confirm dialogs.
        downloads_dir / screenshots_dir: Where artifacts are written.
        accept_downloads: Allow the browser to download files.
        ignore_https_errors: Accept invalid TLS certificates.
        chromium_sandbox: ``None`` uses Playwright's default.  Set ``False``
            for containers that run as root.
        stealth: Legacy configuration field retained for compatibility.
        args: Extra Chromium command line arguments.
    """

    headless: bool = True
    user_data_dir: Path = DEFAULT_USER_DATA_DIR
    channel: str | None = None
    executable_path: str | None = None
    viewport: tuple[int, int] = (1440, 900)
    locale: str = "en-IN"
    timezone_id: str = "Asia/Kolkata"
    user_agent: str | None = None
    default_timeout_ms: int = 15_000
    navigation_timeout_ms: int = 45_000
    slow_mo_ms: int = 0
    whitelist_path: Path = DEFAULT_WHITELIST_PATH
    enforce_whitelist: bool = True
    accept_dialogs: bool = True
    downloads_dir: Path = DEFAULT_DOWNLOADS_DIR
    screenshots_dir: Path = DEFAULT_SCREENSHOTS_DIR
    accept_downloads: bool = True
    ignore_https_errors: bool = False
    chromium_sandbox: bool | None = None
    stealth: bool = False
    args: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.user_data_dir = Path(self.user_data_dir).expanduser()
        self.whitelist_path = Path(self.whitelist_path).expanduser()
        self.downloads_dir = Path(self.downloads_dir).expanduser()
        self.screenshots_dir = Path(self.screenshots_dir).expanduser()
        if len(self.viewport) != 2:
            raise ValueError("viewport must be a (width, height) tuple")
        if self.channel and self.executable_path:
            raise ValueError("use either channel or executable_path, not both")
        managed_flags = {"--remote-debugging-port", "--remote-debugging-address",
                         "--remote-debugging-pipe", "--user-data-dir"}
        if any(arg.split("=", 1)[0] in managed_flags for arg in self.args):
            raise ValueError("Chromium profile and debugging flags are managed by Ultron")
        self.stealth = False

    @classmethod
    def from_env(cls, **overrides: object) -> BrowserConfig:
        """Build a config from ``ULTRON_BROWSER_*`` env vars.

        Explicit keyword arguments win over environment variables.
        """
        values: dict[str, object] = {
            "headless": _env_bool("ULTRON_BROWSER_HEADLESS", True),
            "user_data_dir": _env_path("ULTRON_BROWSER_PROFILE", DEFAULT_USER_DATA_DIR),
            "downloads_dir": _env_path(
                "ULTRON_BROWSER_DOWNLOADS", DEFAULT_DOWNLOADS_DIR
            ),
            "screenshots_dir": _env_path(
                "ULTRON_BROWSER_SCREENSHOTS", DEFAULT_SCREENSHOTS_DIR
            ),
            "whitelist_path": _env_path(
                "ULTRON_BROWSER_WHITELIST", DEFAULT_WHITELIST_PATH
            ),
            "enforce_whitelist": _env_bool("ULTRON_BROWSER_ENFORCE_WHITELIST", True),
            "accept_downloads": _env_bool("ULTRON_BROWSER_DOWNLOADS_ENABLED", True),
            "accept_dialogs": _env_bool("ULTRON_BROWSER_ACCEPT_DIALOGS", True),
        }
        channel = os.getenv("ULTRON_BROWSER_CHANNEL")
        if channel:
            values["channel"] = channel
        executable = os.getenv("ULTRON_BROWSER_EXECUTABLE")
        if executable:
            values["executable_path"] = executable
        slow_mo = os.getenv("ULTRON_BROWSER_SLOW_MO")
        if slow_mo:
            values["slow_mo_ms"] = int(slow_mo)
        locale = os.getenv("ULTRON_BROWSER_LOCALE")
        if locale:
            values["locale"] = locale
        timezone = os.getenv("ULTRON_BROWSER_TIMEZONE")
        if timezone:
            values["timezone_id"] = timezone
        viewport = os.getenv("ULTRON_BROWSER_VIEWPORT")
        if viewport:
            width, height = viewport.lower().split("x", 1)
            values["viewport"] = (int(width), int(height))

        values.update(overrides)
        if not values.get("channel") and not values.get("executable_path"):
            values["executable_path"] = os.getenv("ULTRON_BROWSER_DEFAULT_EXECUTABLE") or None
        return cls(**values)  # type: ignore[arg-type]

    def ensure_dirs(self) -> None:
        """Create the profile, download and screenshot directories."""
        self.user_data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        if os.name == "posix":
            self.user_data_dir.chmod(0o700)
        self.downloads_dir.mkdir(parents=True, exist_ok=True)
        self.screenshots_dir.mkdir(parents=True, exist_ok=True)
