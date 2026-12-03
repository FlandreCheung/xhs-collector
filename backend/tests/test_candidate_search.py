import asyncio
import json
import os
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright
from sqlmodel import Session, select

from backend.core.search import FILTER_GROUPS, SEARCH_RESPONSE_PATH, has_token
from backend.storage.database import open_database
from backend.storage.models import Candidate, Filters, Task, TaskCreate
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


def render_filters(keyword: str) -> str:
    rows = []
    defaults = Filters().model_dump()
    for key, (heading, choices) in FILTER_GROUPS.items():
        options = "".join(
            f'<button data-value="{value}" aria-pressed="{str(value == defaults[key]).lower()}"><span>{label}</span></button>'
            for value, label in choices.items() if (keyword, value) != ("选项缺失", "week")
        )
        rows.append(f'<div data-group="{key}"><span>{heading}</span>{options}</div>')
    return f'''<div style="position:fixed; z-index:10; top:0; background:white" id="filters">
        <button id="filter-trigger">筛选</button><div id="panel" hidden>{''.join(rows)}</div></div>
        <script>
        const keyword = {json.dumps(keyword)};
        const values = {json.dumps(defaults)};
        const fixtureCards = {json.dumps({i: render_card(i) for i in range(101, 107)})};
        const filter = document.querySelector('#filters');
        const panel = document.querySelector('#panel');
        filter.addEventListener('mouseenter', () => panel.hidden = false);
        panel.addEventListener('click', async event => {{
          const choice = event.target.closest('button');
          if (!choice) return;
          const row = choice.closest('[data-group]');
          if (keyword !== '选不中') {{
            row.querySelector('[aria-pressed="true"]').setAttribute('aria-pressed', 'false');
            choice.setAttribute('aria-pressed', 'true');
          }}
          values[row.dataset.group] = choice.dataset.value;
          if (keyword === '组合重置' && row.dataset.group === 'time_range') {{
            panel.querySelector('[data-value="most_liked"]').setAttribute('aria-pressed', 'false');
            panel.querySelector('[data-value="general"]').setAttribute('aria-pressed', 'true');
          }}
          const response = await fetch({json.dumps(SEARCH_RESPONSE_PATH)}, {{
            method: 'POST', headers: {{'Content-Type': 'application/json'}},
            body: JSON.stringify({{keyword, page: 1, filters: values}}),
          }});
          const {{data}} = await response.json();
          setTimeout(() => {{
            document.querySelector('#cards').innerHTML = data.items
              .map(item => fixtureCards[parseInt(item.id, 16)]).join('');
          }}, 250);
        }});
        </script>'''


async def fixture_route(route, *, hide_search=False):
    url = urlsplit(route.request.url)
    if url.path == SEARCH_RESPONSE_PATH:
        params = route.request.post_data_json
        note_type = params["filters"]["note_type"]
        indexes = range(101, 107)
        if params["keyword"] == "筛选无结果":
            indexes = []
        elif params["keyword"] == "同一批重排":
            indexes = reversed(indexes)
        items = [{"id": f"{i:024x}", "note_card": {}} for i in indexes
                 if note_type == "all" or i % 2 == (note_type == "video")]
        await route.fulfill(json={"success": True, "data": {"items": items}})
        return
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
        elif term == "同一批重排":
            body = "".join(render_card(i) for i in range(101, 107))
        else:
            first = "".join(render_card(i) for i in range(1, 15))
            later = "".join(render_card(i) for i in range(14, 37))
            body = first + f'''<template id="more">{later}</template>
                <script>window.addEventListener('wheel', () => {{
                    const more = document.querySelector('#more');
                    if (more) document.body.append(more.content.cloneNode(true));
                }}, {{once: true}});</script>'''
        if term not in {"需要验证", "无结果"}:
            body = f'<div id="cards">{body}</div>' + render_filters(term)
    else:
        body = f"<h1>笔记 {url.path.split('/')[-1]}</h1>" if has_token(route.request.url) else "<p>笔记不可用</p>"
    await route.fulfill(body=body, content_type="text/html; charset=utf-8")


class FixtureAuth:
    def __init__(self, page):
        self.browser = SimpleNamespace(home_url=HOME)
        self.page = page

    @asynccontextmanager
    async def search_page(self, *, distance):
        self.distance = distance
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

    async def run_search(self, keyword, target_count=30, **filters):
        with Session(self.engine) as db:
            params = TaskCreate(keyword=keyword, target_count=target_count, filters=Filters(**filters))
            task = Task(**params.model_dump(), mode="candidate_search")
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

    async def test_all_filter_choices_and_refreshed_cards(self):
        exercised = set()
        for key, (heading, options) in FILTER_GROUPS.items():
            for value, label in options.items():
                with self.subTest(key=key, value=value):
                    task, cards = await self.run_search("筛选验收", 3, **{key: value})
                    self.assertEqual(task.status, "completed", task.logs)
                    self.assertEqual(task.filters[key], value)
                    self.assertIn(f"{heading}「{label}」", task.logs[-3]["message"])
                    self.assertEqual(len(cards), 3)
                    exercised.add((key, value))
                    if value != getattr(Filters(), key):
                        self.assertTrue(all(int(card.note_id, 16) >= 101 for card in cards))
                    if key == "note_type" and value != "all":
                        self.assertEqual({card.type for card in cards}, {value})
                    if key == "distance":
                        self.assertEqual(self.auth.distance, value)
        self.assertEqual(len(exercised), 19)

    async def test_combination_and_filtered_empty_results(self):
        filters = {"sort": "most_liked", "note_type": "video", "time_range": "week"}
        task, cards = await self.run_search("组合筛选", 3, **filters)
        self.assertEqual(task.status, "completed", task.logs)
        self.assertEqual([card.type for card in cards], ["video"] * 3)
        for text in ("排序依据「最多点赞」", "笔记类型「视频」", "发布时间「一周内」"):
            self.assertIn(text, task.logs[-3]["message"])
        task, cards = await self.run_search("筛选无结果", 3, **filters)
        self.assertEqual((task.status, cards), ("completed", []), task.logs)
        self.assertIn("实际找到 0 条", task.logs[-1]["message"])

    async def test_waits_for_reordering_when_the_same_cards_are_returned(self):
        task, cards = await self.run_search("同一批重排", 3, sort="latest")
        self.assertEqual(task.status, "completed", task.logs)
        self.assertEqual([int(card.note_id, 16) for card in cards], [106, 105, 104])

    async def test_missing_unconfirmed_and_reset_filter_fail_without_saving(self):
        for keyword, filters, message in [
            ("选项缺失", {"time_range": "week"}, "未能应用筛选「发布时间 · 一周内」"),
            ("选不中", {"note_type": "video"}, "未能确认筛选「笔记类型 · 视频」"),
            ("组合重置", {"sort": "most_liked", "time_range": "week"}, "未能确认筛选「排序依据 · 最多点赞」"),
        ]:
            with self.subTest(keyword=keyword):
                task, cards = await self.run_search(keyword, 3, **filters)
                self.assertEqual((task.status, cards), ("failed", []), task.logs)
                self.assertIn(message, task.logs[-1]["message"])
