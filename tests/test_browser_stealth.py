import asyncio

from ultron.browser.challenges import detect_bot_challenge, inspect_page_challenge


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


def test_page_intervention_uses_the_visible_challenge():
    class Page:
        url = "https://jobs.example.test/roles/1"

        async def evaluate(self, script):
            return {
                "title": "Verification",
                "text": "Checking your browser",
                "widget": "",
                "frames": ["https://challenges.cloudflare.com/cdn-cgi/challenge-platform/"],
            }

    result = asyncio.run(inspect_page_challenge(Page()))

    assert result["bot_challenge"]["detected"] is True
    assert result["bot_challenge"]["provider"] == "Cloudflare"


def test_indeed_http_restriction_and_google_sign_in_are_reported():
    class Indeed:
        url = "https://in.indeed.com/jobs?q=developer"

    class Google:
        url = "https://accounts.google.com/v3/signin"

    denied = asyncio.run(inspect_page_challenge(Indeed(), http_status=403))
    assert denied["bot_challenge"]["provider"] == "Indeed"

    signin = asyncio.run(inspect_page_challenge(Google()))
    assert signin["authentication_required"]["provider"] == "Google"
