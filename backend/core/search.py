import asyncio
import re
from collections.abc import Callable
from dataclasses import dataclass
from time import monotonic
from urllib.parse import parse_qs, urlencode, urlsplit

from playwright.async_api import Page, TimeoutError as PlaywrightTimeout

CARD_SELECTOR = "section.note-item"
NOTE_PATH = re.compile(r"^/(?:explore|search_result)/([a-f0-9]{24})/?$", re.I)
EMPTY_RESULTS = re.compile(r"没有找到相关|未找到相关|暂无相关|没有相关|搜索无结果|暂无搜索结果|没有搜索到|没有搜到|没有找到匹配")
BLOCKED = re.compile(r"手机号登录|登录后查看搜索结果|访问频繁|操作频繁|安全验证|访问受限")


class SearchError(Exception):
    pass


@dataclass(frozen=True)
class NoteCard:
    note_id: str
    title: str
    type: str
    url: str


@dataclass(frozen=True)
class SearchResult:
    candidates: list[NoteCard]
    reason: str | None = None


async def read_cards(page: Page, origin: str) -> list[NoteCard]:
    cards = await page.locator(CARD_SELECTOR).evaluate_all("""sections => sections.map(section => ({
        links: Array.from(section.querySelectorAll('a[href]'), a => a.href),
        title: section.querySelector('.title')?.textContent?.trim() ?? '',
        video: Boolean(section.querySelector('.play-icon, video')),
    }))""")
    candidates = []
    for card in cards:
        if not card["title"]:
            continue
        note_links = []
        for href in card["links"]:
            url = urlsplit(href)
            match = NOTE_PATH.fullmatch(url.path)
            if f"{url.scheme}://{url.netloc}" == origin and match:
                note_links.append((match[1], href))
        if not note_links:
            continue
        note_id, href = max(note_links, key=lambda item: has_token(item[1]))
        candidates.append(NoteCard(note_id, card["title"], "video" if card["video"] else "image_text", href))
    return candidates


def has_token(url: str) -> bool:
    return bool(parse_qs(urlsplit(url).query).get("xsec_token"))


async def assert_search_available(page: Page) -> None:
    if await page.get_by_text(BLOCKED).filter(visible=True).count():
        raise SearchError("小红书要求登录或验证，请到 Chrome 查看提示后重试。")


async def is_empty(page: Page) -> bool:
    return bool(await page.get_by_text(EMPTY_RESULTS).filter(visible=True).count())


async def collect_candidates(
    page: Page, home_url: str, keyword: str, target: int, save_batch: Callable[[list[NoteCard]], None],
) -> SearchResult:
    home = urlsplit(home_url)
    origin = f"{home.scheme}://{home.netloc}"
    try:
        response = await page.goto(home_url, wait_until="domcontentloaded", timeout=15_000)
        if response is not None and response.status >= 400:
            raise SearchError(f"小红书页面暂时不可用（HTTP {response.status}）。")
        await assert_search_available(page)
        field = page.locator("#search-input")
        if await field.is_visible():
            await field.fill(keyword, timeout=8_000)
            await field.press("Enter", timeout=5_000)
        else:
            # The site's alternate desktop layout can hide the homepage search box.
            query = urlencode({"keyword": keyword})
            response = await page.goto(f"{origin}/search_result?{query}", wait_until="domcontentloaded", timeout=15_000)
            if response is not None and response.status >= 400:
                raise SearchError(f"小红书搜索页暂时不可用（HTTP {response.status}）。")
        await page.wait_for_url(re.compile(rf"^{re.escape(origin)}/search_result/?(?:\?|$)"), timeout=10_000)
        state = page.locator(CARD_SELECTOR).or_(page.get_by_text(EMPTY_RESULTS)).or_(page.get_by_text(BLOCKED))
        await state.filter(visible=True).first.wait_for(state="visible", timeout=12_000)
    except PlaywrightTimeout as error:
        raise SearchError("等待小红书搜索结果超时，请检查 Chrome 页面后重试。") from error

    width, height = await page.evaluate("[window.innerWidth, window.innerHeight]")
    await page.mouse.move(width * 0.65, height * 0.6)
    found: dict[str, NoteCard] = {}
    seen_cards = 0
    idle_rounds = 0
    deadline = monotonic() + 65
    while monotonic() < deadline:
        await assert_search_available(page)
        if not found and await is_empty(page):
            return SearchResult([], "小红书显示没有搜索结果")
        cards = page.locator(CARD_SELECTOR)
        seen_cards = max(seen_cards, await cards.count())
        new_cards = []
        for card in await read_cards(page, origin):
            if card.note_id in found:
                continue
            found[card.note_id] = card
            new_cards.append(card)
            if len(found) >= target:
                break
        save_batch(new_cards)
        if len(found) >= target:
            return SearchResult(list(found.values()))
        idle_rounds = 0 if new_cards else idle_rounds + 1
        if idle_rounds >= 4:
            break
        await page.mouse.wheel(0, 1800)
        await asyncio.sleep(0.9)

    if seen_cards and not found:
        raise SearchError("搜索页有结果，但未能从卡片读取笔记字段。")
    return SearchResult(list(found.values()), "未再发现新的候选笔记" if idle_rounds >= 4 else "已达到搜索等待上限")
