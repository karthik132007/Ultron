import asyncio

from ultron.browser.actions import BrowserActions
from ultron.browser.challenges import detect_bot_challenge


def test_detects_common_challenge_markers():
    result = detect_bot_challenge(
        title="Just a moment...",
        url="https://example.test/jobs",
        html_snippet="<div id='cf-chl-widget'>Checking your browser</div>",
    )

    assert result is not None
    assert result["provider"] == "Cloudflare"
    assert "stop browser actions" in result["reason"]


def test_detects_verification_iframe_url():
    result = detect_bot_challenge(
        frame_urls=["https://newassets.hcaptcha.com/captcha/"]
    )

    assert result is not None
    assert result["provider"] == "hCaptcha"


def test_ordinary_page_has_no_challenge():
    assert detect_bot_challenge(
        title="Software Engineer jobs",
        url="https://jobs.example.test/roles/1",
        html_snippet="<main>Apply for a software engineering role</main>",
    ) is None


def test_navigation_result_includes_detected_challenge():
    class Frame:
        url = "https://challenges.cloudflare.com/cdn-cgi/challenge-platform/"

    class Page:
        url = "https://jobs.example.test/roles/1"
        frames = [Frame()]

        async def title(self):
            return "Verification"

        async def content(self):
            return "<main>Checking your browser</main>"

    result = asyncio.run(
        BrowserActions._include_bot_challenge(Page(), {"url": Page.url})
    )

    assert result["bot_challenge"]["detected"] is True
    assert result["bot_challenge"]["provider"] == "Cloudflare"