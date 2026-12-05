"""Domain whitelist used to keep the agent on job portals.

The agent has a real mouse and keyboard, so a wrong click on an ad could take
it anywhere.  The whitelist is a cheap guard rail: navigation is allowed only
to hosts listed in ``whitelist.json`` (and their subdomains).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from urllib.parse import urlsplit

from .errors import NavigationBlockedError

logger = logging.getLogger(__name__)

_ALLOWED_SCHEMES = {"http", "https"}
_IGNORED_SCHEMES = {"about", "chrome", "chrome-extension", "devtools"}

# Used only if whitelist.json cannot be found (e.g. a broken installation).
DEFAULT_ALLOWED_DOMAINS = [
    "https://in.indeed.com/",
    "https://www.indeed.com/",
    "https://wellfound.com/",
    "https://internshala.com/",
    "https://www.linkedin.com/",
    "https://www.naukri.com/",
]


def _host_from(value: str) -> str | None:
    value = value.strip()
    if not value:
        return None
    if "://" not in value:
        value = "https://" + value
    try:
        host = urlsplit(value).hostname
    except ValueError:
        return None
    if not host:
        return None
    return host.lower().rstrip(".")


def _host_variants(host: str) -> set[str]:
    """Return the host and its www/apex twin.

    A whitelist entry of ``https://www.indeed.com`` should also allow
    ``indeed.com`` and ``secure.indeed.com`` so normal login redirects do not
    trip the guard.
    """
    variants = {host}
    if host.startswith("www."):
        variants.add(host[4:])
    return variants


class DomainWhitelist:
    """Allow navigations to a configured set of domains."""

    def __init__(
        self,
        allowed: list[str] | set[str] | None = None,
        *,
        enforce: bool = True,
    ) -> None:
        self._enforce = enforce
        self._entries: list[str] = []
        self._hosts: set[str] = set()
        for entry in allowed or []:
            self.add(entry, _notify=False)

    @classmethod
    def from_file(
        cls,
        path: str | Path,
        *,
        enforce: bool = True,
        missing_ok: bool = True,
    ) -> DomainWhitelist:
        path = Path(path).expanduser()
        if not path.exists():
            if missing_ok:
                logger.warning(
                    "Whitelist file %s not found; using built-in job portals",
                    path,
                )
                return cls(DEFAULT_ALLOWED_DOMAINS, enforce=enforce)
            raise FileNotFoundError(path)

        with path.open(encoding="utf-8") as handle:
            data = json.load(handle)

        if isinstance(data, list):
            entries = [str(item) for item in data]
        elif isinstance(data, dict):
            entries = [str(item) for item in data.get("allowed", [])]
        else:  # pragma: no cover - defensive
            raise TypeError("whitelist must be a JSON list or an object with 'allowed'")
        return cls(entries, enforce=enforce)

    @property
    def enforce(self) -> bool:
        return self._enforce

    @property
    def entries(self) -> list[str]:
        return list(self._entries)

    @property
    def hosts(self) -> set[str]:
        return set(self._hosts)

    def add(self, url_or_host: str, *, _notify: bool = True) -> None:
        """Add a URL or host (``example.com``) to the whitelist."""
        host = _host_from(url_or_host)
        if not host:
            raise ValueError(f"Invalid whitelist entry: {url_or_host!r}")
        self._entries.append(url_or_host.strip())
        self._hosts.update(_host_variants(host))
        if _notify:
            logger.info("Whitelisted %s", host)

    def allows(self, url: str) -> bool:
        """Return ``True`` when navigation to *url* is permitted."""
        if not self._enforce:
            return True

        url = (url or "").strip()
        if not url:
            return False
        if url == "about:blank":
            return True

        parts = urlsplit(url)
        scheme = parts.scheme.lower()
        if scheme in _IGNORED_SCHEMES:
            return True
        if scheme not in _ALLOWED_SCHEMES:
            return False

        host = (parts.hostname or "").lower().rstrip(".")
        if not host:
            return False

        for allowed in self._hosts:
            if host == allowed or host.endswith("." + allowed):
                return True
        return False

    def ensure(self, url: str) -> str:
        """Raise :class:`NavigationBlockedError` if *url* is not allowed."""
        if self.allows(url):
            return url
        host = urlsplit(url).hostname or url
        raise NavigationBlockedError(
            f"Navigation to {host!r} is blocked. Allowed domains: "
            + ", ".join(sorted(self._hosts))
        )

    def __contains__(self, url: object) -> bool:
        return isinstance(url, str) and self.allows(url)

    def __len__(self) -> int:
        return len(self._hosts)
