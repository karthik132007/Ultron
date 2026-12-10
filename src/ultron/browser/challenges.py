from collections.abc import Iterable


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