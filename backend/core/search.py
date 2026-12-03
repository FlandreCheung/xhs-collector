import asyncio
import re
from collections.abc import Callable
from dataclasses import dataclass
from time import monotonic
from urllib.parse import parse_qs, urlencode, urlsplit

from playwright.async_api import Error as PlaywrightError, Locator, Page, Response, TimeoutError as PlaywrightTimeout

from backend.storage.models import Filters

CARD_SELECTOR = "section.note-item"
NOTE_PATH = re.compile(r"^/(?:explore|search_result)/([a-f0-9]{24})/?$", re.I)
EMPTY_RESULTS = re.compile(r"没有找到相关|未找到相关|暂无相关|没有相关|搜索无结果|暂无搜索结果|没有搜索到|没有搜到|没有找到匹配")
BLOCKED = re.compile(r"手机号登录|登录后查看搜索结果|访问频繁|操作频繁|安全验证|访问受限")
FILTER_GROUPS = {
    "sort": ("排序依据", {
        "general": "综合", "latest": "最新", "most_liked": "最多点赞",
        "most_commented": "最多评论", "most_collected": "最多收藏",
    }),
    "note_type": ("笔记类型", {"all": "不限", "video": "视频", "image_text": "图文"}),
    "time_range": ("发布时间", {"all": "不限", "day": "一天内", "week": "一周内", "half_year": "半年内"}),
    "scope": ("搜索范围", {"all": "不限", "viewed": "已看过", "unviewed": "未看过", "followed": "已关注"}),
    "distance": ("位置距离", {"all": "不限", "same_city": "同城", "nearby": "附近"}),
}
SEARCH_RESPONSE_PATH = "/api/sns/web/v2/search/notes"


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


def filter_choices(filters: Filters) -> list[tuple[str, str]]:
    return [(group, options[getattr(filters, key)]) for key, (group, options) in FILTER_GROUPS.items()]


async def open_filter_panel(page: Page) -> None:
    heading = page.get_by_text("排序依据", exact=True).filter(visible=True)
    if await heading.count():
        return
    trigger = page.get_by_text("筛选", exact=True).filter(visible=True)
    await trigger.hover(timeout=3_000)
    try:
        await heading.wait_for(state="visible", timeout=800)
    except PlaywrightTimeout:
        await trigger.click(timeout=3_000)
        await heading.wait_for(state="visible", timeout=3_000)


def filter_option(page: Page, group: str, label: str) -> Locator:
    row = page.get_by_text(group, exact=True).filter(visible=True).locator("..")
    # Match repeated option labels within their own group. Exclude aria-hidden mirror elements.
    exposed = row.locator("xpath=.//*[not(ancestor-or-self::*[@aria-hidden='true'])]")
    return row.get_by_text(label, exact=True).and_(exposed).filter(visible=True)


async def is_selected(option: Locator) -> bool:
    return await option.evaluate("""el => {
        const selected = node => node.classList.contains('active')
            || ['aria-pressed', 'aria-selected', 'aria-checked'].some(attr => node.getAttribute(attr) === 'true')
            || node.matches(':checked');
        return selected(el) || selected(el.parentElement);
    }""", timeout=2_000)


def is_first_search_response(response: Response, origin: str, keyword: str) -> bool:
    url = urlsplit(response.url)
    if (url.path != SEARCH_RESPONSE_PATH or response.request.method != "POST"
            or f"{url.scheme}://{url.netloc}" not in {origin, "https://so.xiaohongshu.com"}):
        return False
    try:
        params = response.request.post_data_json
    except (PlaywrightError, ValueError):
        return False
    return isinstance(params, dict) and params.get("page") == 1 and params.get("keyword") == keyword


async def apply_search_filters(page: Page, origin: str, keyword: str, filters: Filters) -> list[str] | None:
    choices = filter_choices(filters)
    refreshed_ids = None
    for group, label in choices:
        try:
            await assert_search_available(page)
            await open_filter_panel(page)
            option = filter_option(page, group, label)
            if await is_selected(option):
                continue
            async with page.expect_response(
                lambda response: is_first_search_response(response, origin, keyword), timeout=12_000,
            ) as refresh:
                await option.click(timeout=3_000)
            response = await refresh.value
            await assert_search_available(page)
            if not response.ok:
                raise SearchError(f"筛选「{group} · {label}」刷新失败（HTTP {response.status}）。")
            data = await response.json()
            result = data.get("data") if isinstance(data, dict) and data.get("success") is not False else None
            items = result.get("items") if isinstance(result, dict) else None
            if not isinstance(items, list):
                raise SearchError(f"筛选「{group} · {label}」后，小红书未返回有效搜索结果。")
            refreshed_ids = [
                item["id"] for item in items if isinstance(item, dict) and isinstance(item.get("id"), str)
                and isinstance(item.get("note_card"), dict)
            ]
        except (PlaywrightError, ValueError) as error:
            await assert_search_available(page)
            raise SearchError(f"未能应用筛选「{group} · {label}」，请检查页面选项或搜索是否刷新。") from error

    for group, label in choices:
        try:
            await assert_search_available(page)
            await open_filter_panel(page)
            confirmed = await is_selected(filter_option(page, group, label))
        except PlaywrightError:
            confirmed = False
        if not confirmed:
            raise SearchError(f"未能确认筛选「{group} · {label}」已选中。")
    return refreshed_ids


async def wait_for_filtered_cards(page: Page, origin: str, refreshed_ids: list[str]) -> None:
    rank = {note_id: index for index, note_id in enumerate(dict.fromkeys(refreshed_ids))}
    deadline = monotonic() + 8
    while monotonic() < deadline:
        await assert_search_available(page)
        cards = await read_cards(page, origin)
        if cards and all(card.note_id in rank for card in cards):
            positions = [rank[note_id] for note_id in dict.fromkeys(card.note_id for card in cards)]
            if positions == sorted(positions):
                return
        await asyncio.sleep(0.15)
    raise SearchError("筛选已选中，但页面未显示刷新后的候选，已停止保存结果。")


async def collect_candidates(
    page: Page, home_url: str, keyword: str, target: int, save_batch: Callable[[list[NoteCard]], None],
    *, filters: Filters | None = None, log: Callable[[str], None] | None = None,
) -> SearchResult:
    filters = filters if filters is not None else Filters()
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

    if (filters == Filters() and await is_empty(page)
            and not await page.get_by_text("筛选", exact=True).filter(visible=True).count()):
        return SearchResult([], "小红书显示没有搜索结果")
    refreshed_ids = await apply_search_filters(page, origin, keyword, filters)
    if log is not None:
        log("搜索筛选已确认：" + " / ".join(f"{group}「{label}」" for group, label in filter_choices(filters)) + "。")
    if refreshed_ids == []:
        return SearchResult([], "小红书未返回符合筛选的候选")
    if refreshed_ids is not None:
        await wait_for_filtered_cards(page, origin, refreshed_ids)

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
            if card.note_id in found or (filters.note_type != "all" and card.type != filters.note_type):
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
