import asyncio
import base64

from ultron.browser.screencast import Screencast


class Session:
    def __init__(self):
        self.callbacks = {}
        self.started = asyncio.Event()
        self.acknowledged = asyncio.Queue()
        self.stopped = False
        self.detached = False

    def on(self, name, callback):
        self.callbacks[name] = callback

    async def send(self, method, params=None):
        if method == "Page.startScreencast":
            self.started.set()
        elif method == "Page.screencastFrameAck":
            self.acknowledged.put_nowait(params["sessionId"])
        elif method == "Page.stopScreencast":
            self.stopped = True

    async def detach(self):
        self.detached = True

    def frame(self, number):
        self.callbacks["Page.screencastFrame"](
            {"sessionId": number, "data": base64.b64encode(str(number).encode())}
        )


class Page:
    def __init__(self):
        self.sessions = asyncio.Queue()
        self.context = self

    async def new_cdp_session(self, page):
        assert page is self
        session = Session()
        self.sessions.put_nowait(session)
        return session


def test_shared_cast_bounds_slow_viewer_and_rebinds_on_tab_change():
    async def check():
        page = Page()
        cast = Screencast(lambda: page)

        async with cast.subscribe(15, 60) as fast, cast.subscribe(1, 60) as slow:
            original_page = page
            first = await page.sessions.get()
            await first.started.wait()
            for frame in range(1, 9):
                first.frame(frame)
                assert await fast.get() == str(frame).encode()
                assert await first.acknowledged.get() == frame
            assert original_page.sessions.empty()
            assert slow.qsize() == 1
            assert slow.get_nowait() == b"8"

            # A burst is reduced to its newest frame while each frame is acknowledged.
            for frame in (9, 10, 11, 12):
                first.frame(frame)
            assert await fast.get() == b"12"
            assert [await first.acknowledged.get() for _ in range(4)] == [9, 10, 11, 12]

            async with cast.subscribe(15, 85) as alternate_quality:
                assert alternate_quality is None

            page = Page()
            cast.page_changed()
            assert slow.empty()
            second = await page.sessions.get()
            await second.started.wait()
            assert first.stopped and first.detached
            second.frame(13)
            assert await fast.get() == b"13"

        assert second.stopped and second.detached
        async with cast.subscribe(15, 85) as returning:
            third = await page.sessions.get()
            await third.started.wait()
            third.frame(14)
            assert await returning.get() == b"14"
        assert third.stopped and third.detached

    asyncio.run(asyncio.wait_for(check(), timeout=5))
