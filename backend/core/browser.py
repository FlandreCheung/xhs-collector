import os
import re
from enum import StrEnum
from pathlib import Path
from urllib.parse import urlsplit

from playwright.async_api import BrowserContext, Page, Playwright, async_playwright

HOME_URL = "https://www.xiaohongshu.com/explore"
LOGIN_PROMPT = re.compile(r"手机号登录|登录后查看|扫码登录")
PROFILE_LABEL = re.compile(r"^(我|我的)$")


def configured_geolocation() -> dict[str, float]:
    latitude = os.getenv("XHS_LATITUDE", "")
    longitude = os.getenv("XHS_LONGITUDE", "")
    if not latitude or not longitude:
        raise ValueError("请设置 XHS_LATITUDE（纬度）和 XHS_LONGITUDE（经度），重启服务后再试。")
    try:
        lat, lon = float(latitude), float(longitude)
        if -90 <= lat <= 90 and -180 <= lon <= 180:
            return {"latitude": lat, "longitude": lon}
    except ValueError:
        pass
    raise ValueError("定位坐标无效，纬度须在 −90 至 90，经度须在 −180 至 180。")


class PageSession(StrEnum):
    AUTHENTICATED = "authenticated"
    ANONYMOUS = "anonymous"
    UNKNOWN = "unknown"


class ChromeSession:
    def __init__(self, profile: Path, home_url: str = HOME_URL):
        self.profile = profile
        self.home_url = home_url
        url = urlsplit(home_url)
        self.origin = f"{url.scheme}://{url.netloc}"
        self.playwright: Playwright | None = None
        self.context: BrowserContext | None = None
        self.page: Page | None = None

    async def launch(self) -> None:
        self.profile.mkdir(parents=True, exist_ok=True)
        self.playwright = await async_playwright().start()
        self.context = await self.playwright.chromium.launch_persistent_context(
            self.profile, channel="chrome", headless=False, no_viewport=True, timeout=15_000,
        )
        self.page = self.context.pages[0] if self.context.pages else await self.context.new_page()

    @property
    def window_open(self) -> bool:
        return self.page is not None and not self.page.is_closed()

    def on_site(self) -> bool:
        if not self.window_open:
            return False
        url = urlsplit(self.page.url)
        return f"{url.scheme}://{url.netloc}" == self.origin

    async def open_site(self, *, prompt: bool) -> None:
        await self.page.goto(self.home_url, wait_until="domcontentloaded", timeout=18_000)
        if not prompt or not self.on_site() or await self.login_prompt_visible():
            return
        if await self.session_status() == PageSession.AUTHENTICATED:
            return
        entry = self.page.get_by_role("button", name="登录", exact=True).first
        await entry.click(timeout=5_000)

    async def login_prompt_visible(self) -> bool:
        for label in await self.page.get_by_text(LOGIN_PROMPT).all():
            if await label.is_visible():
                return True
        return False

    async def session_status(self) -> PageSession:
        if not self.on_site():
            return PageSession.UNKNOWN
        if await self.login_prompt_visible():
            return PageSession.ANONYMOUS
        profile_links = self.page.locator(f'a[href^="/user/profile/"], a[href^="{self.origin}/user/profile/"]')
        for label in await profile_links.get_by_text(PROFILE_LABEL, exact=True).all():
            if await label.is_visible():
                return PageSession.AUTHENTICATED
        for entry in await self.page.get_by_role("button", name="登录", exact=True).all():
            if await entry.is_visible():
                return PageSession.ANONYMOUS
        return PageSession.UNKNOWN

    async def bring_to_front(self) -> None:
        await self.page.bring_to_front()

    async def clear_login(self) -> None:
        await self.page.goto("about:blank", timeout=5_000)
        await self.context.clear_cookies()
        cdp = await self.context.new_cdp_session(self.page)
        try:
            await cdp.send("Storage.clearDataForOrigin", {"origin": self.origin, "storageTypes": "all"})
        finally:
            await cdp.detach()

    async def close(self) -> None:
        context, playwright = self.context, self.playwright
        self.context = self.playwright = self.page = None
        try:
            if context is not None:
                await context.close()
        finally:
            if playwright is not None:
                await playwright.stop()
