import asyncio
from collections.abc import Iterable
from typing import Any
from urllib.parse import urlsplit

from playwright.async_api import Error as PlaywrightError, Page


_CHALLENGE_MARKERS = (
    ("Cloudflare", ("cf_chl_opt", "cf-chl-", "challenge-platform", "just a moment")),
    ("reCAPTCHA", ("google.com/recaptcha", "g-recaptcha", "recaptcha/api.js")),
    ("hCaptcha", ("hcaptcha.com", "h-captcha", "hcaptcha")),
    ("PerimeterX", ("_pxcaptcha", "perimeterx", "px-captcha")),
    ("DataDome", ("datadome", "captcha-delivery.com", "dd-captcha")),
    (
        "Human verification",
        ("verify you are human", "confirm you are not a robot", "human verification"),
    ),
)


def detect_bot_challenge(
    *,
    title: str = "",
    url: str = "",
    html_snippet: str = "",
    frame_urls: Iterable[str] = (),
) -> dict[str, str] | None:
    """Identify common verification pages so automation can stop and report them."""
    text = " ".join((title, url, html_snippet, *frame_urls)).casefold()
    for provider, markers in _CHALLENGE_MARKERS:
        if any(marker in text for marker in markers):
            return {
                "provider": provider,
                "reason": "A verification challenge was detected; stop browser actions and request human assistance.",
            }
    return None


def is_google_sign_in(url: str) -> bool:
    return urlsplit(url).hostname == "accounts.google.com"


def same_site(first: str, second: str) -> bool:
    def host(url: str) -> str:
        hostname = (urlsplit(url).hostname or "").removeprefix("www.")
        return "indeed.com" if hostname.endswith(".indeed.com") else hostname

    left, right = host(first), host(second)
    return bool(
        left and right
        and (left == right or left.endswith("." + right) or right.endswith("." + left))
    )


async def inspect_page_challenge(
    page: Page, *, http_status: int | None = None
) -> dict[str, Any] | None:
    """Return intervention metadata, or None if the document is in transition."""
    url = page.url
    hostname = urlsplit(url).hostname or ""
    if is_google_sign_in(url):
        return {
            "authentication_required": {
                "provider": "Google",
                "reason": "Authorize Google API access with OAuth 2.0 in your system browser.",
            }
        }

    indeed = hostname == "indeed.com" or hostname.endswith(".indeed.com")
    if indeed and http_status in {403, 429}:
        return {
            "bot_challenge": {
                "detected": True,
                "provider": "Indeed",
                "reason": f"Indeed returned HTTP {http_status}. Pause automation and use an authorized source or permitted manual intervention.",
            }
        }

    try:
        details = await asyncio.wait_for(
            page.evaluate("""() => ({
                title: document.title,
                text: document.body?.innerText.slice(0, 8192) ?? '',
                frames: [...document.querySelectorAll('iframe')]
                    .filter(frame => frame.offsetWidth && frame.offsetHeight
                        && getComputedStyle(frame).visibility === 'visible')
                    .map(frame => frame.src).slice(0, 32),
                widget: document.querySelector(
                    '[id^="cf-chl-"], #_pxcaptcha, .px-captcha, .dd-captcha'
                )?.outerHTML.slice(0, 200) ?? ''
            })"""),
            timeout=2,
        )
    except (PlaywrightError, TimeoutError):
        return None
    if url != page.url:
        return None

    challenge = detect_bot_challenge(
        title=details["title"],
        url=url,
        html_snippet=f'{details["text"]} {details["widget"]}',
        frame_urls=details["frames"],
    )
    if not challenge and indeed and details["title"].strip().casefold() in {
        "access denied", "request blocked", "too many requests",
    }:
        challenge = {
            "provider": "Indeed",
            "reason": "Indeed restricted access to this page. Pause automation.",
        }
    return {"bot_challenge": {"detected": True, **challenge}} if challenge else {}
