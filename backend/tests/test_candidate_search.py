import asyncio
import os
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright
from sqlmodel import Session, select

from backend.core.search import has_token
from backend.storage.database import open_database
from backend.storage.models import Candidate, Task, TaskCreate
from backend.tasks.candidate_search import run_candidate_search

ORIGIN = "http://step4.test"
HOME = ORIGIN + "/explore"


def render_card(index: int) -> str:
    note_id = f"{index:024x}"
    icon = '<span class="play-icon"></span>' if index % 2 else ""
    return f'''<section class="note-item" style="height:100px">
      <a href="/explore/{note_id}">封面</a>
      <a href="/search_result/{note_id}?xsec_token=source%2F{index}&amp;xsec_source=pc_search" class="title">候选 {index}</a>
      {icon}
    </section>'''


async def fixture_route(route, *, hide_search=False):
    url = urlsplit(route.request.url)
    if url.path == "/explore":
        hidden = " hidden" if hide_search else ""
        body = f'<form action="/search_result"{hidden}><input id="search-input" name="keyword"></form>'
    elif url.path.rstrip("/") == "/search_result":
        term = parse_qs(url.query).get("keyword", [""])[0]
        if term == "无结果":
            body = "<p>没有找到相关结果</p>"
        elif term == "需要验证":
            body = "<p>访问频繁</p>"
        elif term == "少量":
            body = render_card(1) + render_card(1)
        else:
            first = "".join(render_card(i) for i in range(1, 15))
            later = "".join(render_card(i) for i in range(14, 37))
            body = first + f'''<template id="more">{later}</template>
                <script>window.addEventListener('wheel', () => {{
                    document.body.append(document.querySelector('#more').content.cloneNode(true));
                }}, {{once: true}});</script>'''
    else:
        body = f"<h1>笔记 {url.path.split('/')[-1]}</h1>" if has_token(route.request.url) else "<p>笔记不可用</p>"
    await route.fulfill(body=body, content_type="text/html; charset=utf-8")


class FixtureAuth:
    def __init__(self, page):
        self.browser = SimpleNamespace(home_url=HOME)
        self.page = page

    @asynccontextmanager
    async def search_page(self):
        yield self.page


@unittest.skipUnless(os.getenv("XHS_TEST_CHROME") == "1", "requires installed Chrome")
class CandidateSearchTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        playwright = await self.enterAsyncContext(async_playwright())
        browser = await playwright.chromium.launch(channel="chrome")
        self.addAsyncCleanup(browser.close)
        page = await browser.new_page(viewport={"width": 800, "height": 500})
        await page.route(f"{ORIGIN}/**", fixture_route)
        self.auth = FixtureAuth(page)
        folder = self.enterContext(TemporaryDirectory())
        self.engine = open_database(Path(folder) / "app.db")
        self.addCleanup(self.engine.dispose)

    async def run_search(self, keyword):
        with Session(self.engine) as db:
            task = Task(**TaskCreate(keyword=keyword, target_count=30).model_dump(), mode="candidate_search")
            db.add(task)
            db.commit()
            task_id = task.id
        await asyncio.wait_for(run_candidate_search(self.engine, task_id, self.auth), timeout=14)
        with Session(self.engine) as db:
            task = db.get(Task, task_id)
            cards = list(db.exec(select(Candidate).where(Candidate.task_id == task_id).order_by(Candidate.position)))
        return task, cards

    async def test_scroll_to_target_and_preserve_full_links(self):
        task, cards = await self.run_search("候选验收")
        self.assertEqual((task.status, task.candidate_count, task.progress), ("completed", 30, 100))
        self.assertEqual(len({card.note_id for card in cards}), 30)
        self.assertEqual([card.position for card in cards], list(range(1, 31)))
        self.assertEqual({card.type for card in cards}, {"image_text", "video"})
        self.assertTrue(all(card.title and card.url.startswith(ORIGIN) and has_token(card.url) for card in cards))
        self.assertTrue(cards[0].url.endswith("xsec_token=source%2F1&xsec_source=pc_search"))
        await self.auth.page.goto(cards[0].url)
        self.assertEqual(await self.auth.page.locator("h1").inner_text(), f"笔记 {cards[0].note_id}")

    async def test_search_when_homepage_hides_search_box(self):
        await self.auth.page.unroute(f"{ORIGIN}/**", fixture_route)

        async def hidden_search_route(route):
            url = urlsplit(route.request.url)
            if url.path == "/search_result":
                await route.fulfill(
                    body="<script>location.replace('/search_result/' + location.search)</script>",
                    content_type="text/html; charset=utf-8",
                )
                return
            await fixture_route(route, hide_search=True)

        await self.auth.page.route(f"{ORIGIN}/**", hidden_search_route)
        task, cards = await self.run_search("少量")
        self.assertEqual((task.status, task.candidate_count, len(cards)), ("completed", 1, 1), task.logs)

    async def test_short_empty_and_challenge(self):
        for keyword, status, count, text in [
            ("少量", "completed", 1, "实际找到 1 条"),
            ("无结果", "completed", 0, "实际找到 0 条"),
            ("需要验证", "failed", 0, "要求登录或验证"),
        ]:
            with self.subTest(keyword=keyword):
                task, cards = await self.run_search(keyword)
                self.assertEqual((task.status, task.candidate_count, len(cards)), (status, count, count))
                self.assertIn(text, task.logs[-1]["message"])
