"""Exceptions raised by the Ultron browser engine."""

from __future__ import annotations


class BrowserError(RuntimeError):
    """Base class for every browser engine error."""


class BrowserNotStartedError(BrowserError):
    """The browser was used before :meth:`BrowserManager.start`."""


class BrowserLaunchError(BrowserError):
    """Chromium could not be launched."""


class NavigationBlockedError(BrowserError):
    """A navigation was attempted outside of the allowed domains."""


class ElementNotFoundError(BrowserError):
    """No element matched the ref / selector / text that was given."""


class BrowserActionError(BrowserError):
    """A browser action failed (timeout, detached element, ...)."""
