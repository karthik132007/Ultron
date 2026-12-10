"""Log in to job portals once; later agent runs reuse the saved profile.

Run::

    uv run python -m ultron.browser.login
    uv run python -m ultron.browser.login https://in.indeed.com/ https://wellfound.com/
"""

from __future__ import annotations

import argparse
import asyncio
import json
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from .challenges import is_google_sign_in
from .config import BrowserConfig
from .manager import BrowserManager


def _dedupe_urls(urls: list[str]) -> list[str]:
    """Keep one URL per site family (in.indeed.com + www.indeed.com -> one)."""
    seen: list[str] = []
    result: list[str] = []
    for url in urls:
        host = (urlsplit(url).hostname or "").lower().removeprefix("www.")
        if not host:
            continue
        if any(
            host == known or host.endswith("." + known) or known.endswith("." + host)
            for known in seen
        ):
            continue
        seen.append(host)
        result.append(url)
    return result


async def run(args: argparse.Namespace) -> None:
    overrides: dict[str, object] = {"headless": args.headless}
    if args.profile:
        overrides["user_data_dir"] = Path(args.profile).expanduser()
    if args.channel:
        overrides["channel"] = args.channel
    config = BrowserConfig.from_env(**overrides)

    async with BrowserManager(config) as manager:
        urls = args.urls or manager.whitelist.entries
        urls = _dedupe_urls(urls)
        if not urls:
            urls = ["about:blank"]

        for index, url in enumerate(urls):
            if is_google_sign_in(url):
                print("Authorize Google API access with OAuth 2.0 in your system browser.")
                continue
            try:
                if index == 0:
                    page = await manager.current_page()
                else:
                    page = await manager.new_page()
                await page.goto(url, wait_until="domcontentloaded")
            except Exception as exc:  # noqa: BLE001 - keep opening the rest
                print(f"Could not open {url}: {exc}")

        print("\n" + "=" * 68)
        print("Log in to the sites in the browser window.")
        print("The browser saves your site sessions in:")
        print(f"  {config.user_data_dir}")
        print("When you are done, come back here and press Enter.")
        print("=" * 68 + "\n")

        try:
            await asyncio.to_thread(input, "Press Enter to save the profile... ")
        except (KeyboardInterrupt, EOFError):
            print("\nSaving profile anyway...")

        if args.storage_state:
            path = Path(args.storage_state).expanduser()
            path.parent.mkdir(parents=True, exist_ok=True)
            state = await manager.context.storage_state()
            output = tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=path.parent, delete=False
            )
            temporary = Path(output.name)
            try:
                with output:
                    json.dump(state, output)
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)
            print(f"Storage state exported to {path}")

        status = await manager.status()
        print(f"Profile saved ({len(status['tabs'])} tab(s)).")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Open job portals and persist the login profile."
    )
    parser.add_argument(
        "urls",
        nargs="*",
        help="URLs to open. Defaults to every domain in whitelist.json.",
    )
    parser.add_argument(
        "--profile",
        help="Persistent profile directory (default: ~/.ultron/browser_profile).",
    )
    parser.add_argument(
        "--channel",
        help="Browser channel, e.g. 'chrome' to use installed Google Chrome.",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        help="Run without a window (not useful for manual login).",
    )
    parser.add_argument(
        "--storage-state",
        help="Optional path to export Playwright storage state JSON.",
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    try:
        asyncio.run(run(args))
    except KeyboardInterrupt:
        print("\nInterrupted; profile should still be on disk.")


if __name__ == "__main__":
    main()
