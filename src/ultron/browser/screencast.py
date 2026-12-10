"""Share one Playwright CDP screencast among compatible live viewers."""

from __future__ import annotations

import asyncio
import base64
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, suppress

from playwright.async_api import Error as PlaywrightError, Page

logger = logging.getLogger(__name__)
_CDP_TIMEOUT = 3
_FIRST_FRAME_TIMEOUT = 2


class Screencast:
    def __init__(self, active_page: Callable[[], Page | None]) -> None:
        self._active_page = active_page
        self._viewers: dict[asyncio.Queue[bytes], float] = {}
        self._quality = 60
        self._latest: bytes | None = None
        self._worker: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()
        self._wake = asyncio.Event()
        self._page_generation = 0

    @asynccontextmanager
    async def subscribe(
        self, fps: float, quality: int
    ) -> AsyncIterator[asyncio.Queue[bytes] | None]:
        """Give each viewer one pending frame. None requests the legacy capture path."""
        frames: asyncio.Queue[bytes] | None = None
        async with self._lock:
            if not self._viewers or quality == self._quality:
                frames = asyncio.Queue(maxsize=1)
                self._viewers[frames] = fps
                if self._latest is not None:
                    frames.put_nowait(self._latest)
                if self._worker is None:
                    self._quality = quality
                    self._worker = asyncio.create_task(self._run())

        try:
            yield frames
        finally:
            if frames is not None:
                async with self._lock:
                    del self._viewers[frames]
                    if not self._viewers:
                        worker, self._worker = self._worker, None
                        self._latest = None
                        if worker is not None:
                            worker.cancel()
                            await asyncio.gather(worker, return_exceptions=True)

    def page_changed(self) -> None:
        """Discard frames from the previous tab and rebind to the active page."""
        self._page_generation += 1
        self._latest = None
        for frames in self._viewers:
            if not frames.empty():
                frames.get_nowait()
        self._wake.set()

    def _publish(self, page: Page, image: bytes) -> None:
        if page is not self._active_page() or not self._viewers:
            return
        self._latest = image
        for frames in self._viewers:
            if frames.full():
                frames.get_nowait()
            frames.put_nowait(image)

    async def _run(self) -> None:
        while True:
            page = self._active_page()
            if page is None:
                self._wake.clear()
                await self._wake.wait()
                continue

            generation = self._page_generation
            try:
                await self._cast(page, generation)
            except (PlaywrightError, TimeoutError, ValueError) as exc:
                logger.debug("CDP screencast unavailable: %s", exc)
                # Some Chromium versions or targets cannot cast. Keep the
                # same viewers fed and retry CDP after a short cooldown.
                for _ in range(3):
                    if generation != self._page_generation:
                        break
                    self._wake.clear()
                    try:
                        image = await page.screenshot(
                            type="jpeg", quality=self._quality, timeout=2000
                        )
                    except PlaywrightError:
                        pass
                    else:
                        if generation != self._page_generation:
                            break
                        self._publish(page, image)
                    if generation == self._page_generation:
                        with suppress(TimeoutError):
                            await asyncio.wait_for(self._wake.wait(), timeout=1)

    async def _cast(self, page: Page, generation: int) -> None:
        session = await asyncio.wait_for(page.context.new_cdp_session(page), _CDP_TIMEOUT)
        pending: asyncio.Queue[dict] = asyncio.Queue(maxsize=4)
        overflow = False
        closed = False
        first_frame = True

        def on_frame(event: dict) -> None:
            nonlocal overflow
            try:
                pending.put_nowait(event)
            except asyncio.QueueFull:
                # End this cast if traffic exceeds Chromium's in-flight window.
                # Dropping an unacknowledged event would leave Chrome stalled.
                overflow = True
            self._wake.set()

        def on_close(_session) -> None:
            nonlocal closed
            closed = True
            self._wake.set()

        try:
            session.on("Page.screencastFrame", on_frame)
            session.on("close", on_close)
            await asyncio.wait_for(
                session.send(
                    "Page.startScreencast",
                    {"format": "jpeg", "quality": self._quality, "everyNthFrame": 1},
                ),
                _CDP_TIMEOUT,
            )
            while generation == self._page_generation:
                if closed:
                    raise ValueError("CDP screencast session closed")
                if overflow:
                    raise ValueError("Chromium exceeded the screencast frame window")
                if pending.empty():
                    self._wake.clear()
                    await asyncio.wait_for(
                        self._wake.wait(), _FIRST_FRAME_TIMEOUT if first_frame else None
                    )
                    continue

                # Decode only the newest queued JPEG and acknowledge the
                # rendered or discarded frames through the same CDP session.
                frames = [pending.get_nowait() for _ in range(pending.qsize())]
                self._publish(page, base64.b64decode(frames[-1]["data"], validate=True))
                first_frame = False
                await asyncio.sleep(1 / max(self._viewers.values()))
                for frame in frames:
                    await asyncio.wait_for(
                        session.send("Page.screencastFrameAck", {"sessionId": frame["sessionId"]}),
                        _CDP_TIMEOUT,
                    )
        finally:
            with suppress(PlaywrightError, TimeoutError):
                await asyncio.wait_for(session.send("Page.stopScreencast"), _CDP_TIMEOUT)
            with suppress(PlaywrightError, TimeoutError):
                await asyncio.wait_for(session.detach(), _CDP_TIMEOUT)
