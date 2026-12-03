import asyncio
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend.core.auth import AuthManager, LoginRequired
from backend.core.search import SearchError


class LoginFixture(BaseHTTPRequestHandler):
    def do_GET(self):
        cookie = self.headers.get("Cookie", "")
        if self.path == "/complete" or "xhs_test_session=valid" in cookie:
            markup = '<nav><a href="/user/profile/test"><span>我</span></a></nav>'
        else:
            markup = '''<button onclick="document.querySelector('section').hidden = false">登录</button>
              <section hidden>扫码登录 <a href="/complete">完成模拟登录</a></section>'''
        if self.path == "/complete":
            markup += '<script>localStorage.setItem("login-test", "valid")</script>'

        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        if self.path == "/complete":
            self.send_header("Set-Cookie", "xhs_test_session=valid; Max-Age=86400; Path=/; HttpOnly")
        self.end_headers()
        self.wfile.write(markup.encode())

    def log_message(self, *args):
        pass


@unittest.skipUnless(os.getenv("XHS_TEST_CHROME") == "1", "requires installed headed Chrome")
class ChromeAuthTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = self.enterContext(TemporaryDirectory(prefix="xhs-chrome-test-"))
        self.profile = Path(temp) / "chrome-profile"
        fixture = ThreadingHTTPServer(("127.0.0.1", 0), LoginFixture)
        self.addCleanup(fixture.server_close)
        thread = threading.Thread(target=fixture.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(fixture.shutdown)
        self.home = f"http://127.0.0.1:{fixture.server_port}/"

    def manager(self):
        auth = AuthManager(self.profile, self.home, poll_seconds=0.1)
        self.addAsyncCleanup(auth.close)
        return auth

    async def wait_for(self, auth, state, *, seconds=10):
        for _ in range(seconds * 10):
            if auth.state.status == state:
                return
            await asyncio.sleep(0.1)
        self.fail(f"Expected {state}, got {auth.state}")

    async def test_profile_restore_logout_and_login_again(self):
        auth = self.manager()
        await auth.login()
        await self.complete_login(auth)
        await auth.close()

        restored = self.manager()
        restored.restore()
        await self.wait_for(restored, "logged_in")
        self.assertEqual(await restored.browser.page.evaluate("localStorage.getItem('login-test')"), "valid")
        self.assertEqual((await restored.logout()).status, "logged_out")
        self.assertFalse(restored.marker.exists())

        after_logout = self.manager()
        after_logout.restore()
        self.assertEqual(after_logout.state.status, "logged_out")
        await after_logout.login()
        await self.login_prompt(after_logout)
        self.assertIsNone(await after_logout.browser.page.evaluate("localStorage.getItem('login-test')"))
        self.assertEqual(await after_logout.browser.context.cookies(self.home), [])
        await self.complete_login(after_logout)

    async def test_reopen_uses_existing_session_and_reuses_the_open_window(self):
        auth = self.manager()
        with self.assertRaises(LoginRequired):
            await auth.open_window()

        await auth.login()
        await self.complete_login(auth)
        previous_page = auth.browser.page
        self.assertEqual((await auth.open_window()).status, "logged_in")
        self.assertIs(auth.browser.page, previous_page)

        await previous_page.close()
        self.assertEqual(auth.state.status, "logged_in")
        self.assertEqual((await auth.open_window()).status, "logging_in")
        await self.wait_for(auth, "logged_in")
        self.assertIsNot(auth.browser.page, previous_page)
        self.assertTrue(auth.browser.on_site())
        self.assertTrue(await auth.browser.page.get_by_role("link", name="我", exact=True).is_visible())

        await auth.browser.context.clear_cookies()
        await auth.browser.page.close()
        self.assertEqual((await auth.open_window()).status, "logging_in")
        await self.wait_for(auth, "logged_out", seconds=16)
        self.assertIn("登录已失效", auth.state.message)
        self.assertFalse(auth.marker.exists())

    async def test_distance_search_grants_and_clears_site_geolocation(self):
        auth = self.manager()
        with patch.dict(os.environ, {"XHS_LATITUDE": "", "XHS_LONGITUDE": ""}):
            with self.assertRaisesRegex(SearchError, r"同城.*XHS_LATITUDE"):
                async with auth.search_page(distance="same_city"):
                    self.fail("Missing geolocation must prevent distance search")
        with patch.dict(os.environ, {"XHS_LATITUDE": "91", "XHS_LONGITUDE": "121.4737"}):
            with self.assertRaisesRegex(SearchError, r"附近.*坐标无效"):
                async with auth.search_page(distance="nearby"):
                    self.fail("Invalid geolocation must prevent distance search")

        await auth.login()
        await self.complete_login(auth)
        permission = "navigator.permissions.query({name:'geolocation'}).then(p => p.state)"
        previous_permission = await auth.browser.page.evaluate(permission)
        with patch.dict(os.environ, {"XHS_LATITUDE": "31.2304", "XHS_LONGITUDE": "121.4737"}):
            async with auth.search_page(distance="nearby") as page:
                await page.goto(self.home)
                self.assertEqual(await page.evaluate(permission), "granted")
                coords = await page.evaluate("""() => new Promise((resolve, reject) => {
                  navigator.geolocation.getCurrentPosition(({coords}) => {
                    resolve([coords.latitude, coords.longitude]);
                  }, error => reject(new Error(error.message)), {timeout: 3000});
                })""")
                self.assertEqual(coords, [31.2304, 121.4737])
        self.assertEqual(await auth.browser.page.evaluate(permission), previous_permission)

    async def login_prompt(self, auth):
        for _ in range(100):
            if auth.browser.on_site() and await auth.browser.login_prompt_visible():
                return
            self.assertEqual(auth.state.status, "logging_in", auth.state)
            await asyncio.sleep(0.1)
        self.fail("Login prompt never appeared")

    async def complete_login(self, auth):
        await self.login_prompt(auth)
        await auth.browser.page.get_by_role("link", name="完成模拟登录").click()
        await self.wait_for(auth, "logged_in")

    async def test_closing_the_pending_window_clears_logging_in(self):
        auth = self.manager()
        self.assertEqual((await auth.login()).status, "logging_in")
        await self.login_prompt(auth)
        self.assertEqual((await auth.login()).status, "logging_in")
        self.assertEqual(len(auth.browser.context.pages), 1)
        await auth.browser.page.close()
        await self.wait_for(auth, "logged_out")
        self.assertIn("窗口已关闭", auth.state.message)
