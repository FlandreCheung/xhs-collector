import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from time import monotonic
from typing import Literal

from playwright.async_api import Error as PlaywrightError, TimeoutError as PlaywrightTimeout
from pydantic import BaseModel

from .browser import HOME_URL, ChromeSession, PageSession, configured_geolocation
from .search import FILTER_GROUPS, SearchError

logger = logging.getLogger(__name__)


class AuthState(BaseModel):
    status: Literal["logged_out", "logging_in", "logged_in"]
    message: str | None = None


class LoginRequired(Exception):
    pass


class AuthManager:
    def __init__(self, profile: Path, home_url: str = HOME_URL, poll_seconds: float = 1):
        self.marker = profile / ".xhs-login-verified"
        self.browser = ChromeSession(profile, home_url)
        self.poll_seconds = poll_seconds
        self.state = AuthState(status="logged_out")
        self._watcher: asyncio.Task | None = None
        self._commands = asyncio.Lock()

    def restore(self) -> None:
        if self.marker.is_file():
            self._start(restore=True)

    def _start(self, *, restore: bool) -> None:
        message = "正在检查上次保留的登录状态…" if restore else "请在 Chrome 窗口使用小红书 App 扫码。"
        self.state = AuthState(status="logging_in", message=message)
        self._watcher = asyncio.create_task(self._watch(restore=restore))

    async def login(self) -> AuthState:
        async with self._commands:
            if self.state.status == "logged_out":
                await self._stop_watcher()
                await self._close_browser()
                self._start(restore=False)
            return self.state

    async def open_window(self) -> AuthState:
        async with self._commands:
            if self.state.status != "logged_in":
                raise LoginRequired
            if self.browser.window_open:
                try:
                    await self.browser.bring_to_front()
                    return self.state
                except PlaywrightError:
                    if self.browser.window_open:
                        raise
            # Let the old watcher finish closing Chrome before reopening the same profile.
            if self._watcher is not None:
                await asyncio.shield(self._watcher)
            if self.state.status != "logged_in":
                raise LoginRequired
            self._start(restore=True)
            return self.state

    async def _watch(self, *, restore: bool) -> None:
        try:
            await self.browser.launch()
            try:
                await self.browser.open_site(prompt=not restore)
            except PlaywrightTimeout:
                if not self.browser.on_site():
                    raise
            started = monotonic()
            anonymous_since = None
            unknown_since = None
            while self.browser.window_open:
                evidence = await self.browser.session_status()
                now = monotonic()
                if evidence != PageSession.UNKNOWN:
                    unknown_since = None
                if evidence == PageSession.AUTHENTICATED:
                    if self.state.status != "logged_in":
                        self.marker.touch()
                        self.state = AuthState(status="logged_in")
                    anonymous_since = None
                elif evidence == PageSession.ANONYMOUS:
                    if anonymous_since is None:
                        anonymous_since = now
                    checking_saved = restore and now - started >= 8
                    if (checking_saved or self.state.status == "logged_in") and now - anonymous_since >= 2:
                        self.marker.unlink(missing_ok=True)
                        self.state = AuthState(status="logged_out", message="登录已失效，请重新扫码。")
                        return
                else:
                    anonymous_since = None
                    if unknown_since is None:
                        unknown_since = now
                restore_timed_out = restore and now - started >= 16
                page_unrecognized = unknown_since is not None and now - unknown_since >= 18
                if self.state.status == "logging_in" and (restore_timed_out or page_unrecognized):
                    self.state = AuthState(status="logged_out", message="暂时无法确认登录状态，请打开 Chrome 重试。")
                    return
                await asyncio.sleep(self.poll_seconds)
        except asyncio.CancelledError:
            raise
        except (PlaywrightError, OSError):
            if self.browser.page is None or self.browser.window_open:
                logger.warning("Could not open or inspect the Chrome login window")
                self.state = AuthState(status="logged_out", message="无法打开或检查登录窗口，请确认已安装 Google Chrome，并检查网络后重试。")
        finally:
            if not asyncio.current_task().cancelling():
                await self._close_browser()
                if self.state.status == "logging_in":
                    self.state = AuthState(status="logged_out", message="登录窗口已关闭。")

    @asynccontextmanager
    async def search_page(self, *, distance: str = "all"):
        location = None
        if distance != "all":
            label = FILTER_GROUPS["distance"][1][distance]
            try:
                location = configured_geolocation()
            except ValueError as error:
                raise SearchError(f"位置距离「{label}」不可用。{error}") from error
        if self.state.status == "logged_in" and not self.browser.window_open:
            try:
                await self.open_window()
            except LoginRequired as error:
                raise SearchError("请先登录小红书。") from error
        deadline = monotonic() + 30
        while self.state.status == "logging_in" and monotonic() < deadline:
            await asyncio.sleep(0.25)
        async with self._commands:
            if self.state.status != "logged_in" or not self.browser.window_open:
                raise SearchError("未能确认小红书登录，请打开 Chrome 检查登录状态。")
            context = self.browser.context
            page = await context.new_page()
            try:
                if location is not None:
                    try:
                        await context.set_geolocation(location)
                        await context.grant_permissions(["geolocation"], origin=self.browser.origin)
                    except PlaywrightError as error:
                        raise SearchError(f"位置距离「{label}」无法设置 Chrome 定位权限。") from error
                yield page
            finally:
                with suppress(PlaywrightError):
                    await page.close()
                if location is not None:
                    with suppress(PlaywrightError):
                        await context.clear_permissions()
                    with suppress(PlaywrightError):
                        await context.set_geolocation(None)

    async def logout(self) -> AuthState:
        async with self._commands:
            if self.state.status == "logged_out" and not self.marker.exists():
                return self.state
            await self._stop_watcher()
            try:
                if not self.browser.window_open:
                    await self._close_browser()
                    await self.browser.launch()
                await self.browser.clear_login()
                self.marker.unlink(missing_ok=True)
                self.state = AuthState(status="logged_out")
                return self.state
            except (PlaywrightError, OSError):
                self.state = AuthState(status="logged_out", message="无法确认本地登录状态，请重试退出。")
                raise
            finally:
                await self._close_browser()

    async def _close_browser(self) -> None:
        with suppress(PlaywrightError):
            await self.browser.close()

    async def _stop_watcher(self) -> None:
        if self._watcher is not None:
            self._watcher.cancel()
            with suppress(asyncio.CancelledError):
                await self._watcher
            self._watcher = None

    async def close(self) -> None:
        async with self._commands:
            await self._stop_watcher()
            await self._close_browser()
