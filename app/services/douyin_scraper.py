import asyncio
import base64
import json
import logging
import re
import time
from io import BytesIO
from typing import Dict, List, Optional, Sequence, Set, Tuple
from urllib.parse import quote

import requests
from PIL import Image, ImageEnhance, ImageOps
from playwright.async_api import Page

from app.core.config import config
from app.services.browser_manager import browser_manager
from app.services.captcha_solver import captcha_solver

logger = logging.getLogger(__name__)


_WHITESPACE_RE = re.compile(r"\s+")
_TIME_KEYWORDS = (
    "刚刚",
    "分钟前",
    "秒前",
    "小时前",
    "天前",
    "周前",
    "月前",
    "年前",
    "昨天",
    "前天",
    "今天",
)
_DATE_PATTERNS = (
    re.compile(r"^\d{1,2}月\d{1,2}日$"),
    re.compile(r"^\d{4}年\d{1,2}月\d{1,2}日$"),
    re.compile(r"^\d{4}-\d{1,2}-\d{1,2}$"),
)
_DURATION_RE = re.compile(r"^\d{1,2}:\d{2}$")
_METRIC_RE = re.compile(r"^\d+(?:\.\d+)?万?$")
_VIDEO_ID_RE = re.compile(r"(?:/video/|/note/|modal_id=|aweme_id=)(\d{8,25})")
_PHONE_RE = re.compile(r"1[3-9]\d{9}")
_GENDER_RE = re.compile(r"(^|[\s·|/])(?P<gender>男|女)(?=$|[\s·|/])")
_REGION_LABELS = ("IP属地", "地区", "地址", "常住地", "所在地")
_COVER_CROP_RATIOS: Tuple[Tuple[float, float, float, float], ...] = (
    (0.00, 0.00, 1.00, 1.00),
    (0.04, 0.06, 0.96, 0.88),
    (0.08, 0.10, 0.92, 0.80),
    (0.00, 0.20, 1.00, 0.90),
)


def _normalize_text(text: str) -> str:
    if not text:
        return ""
    text = (
        text.replace("\u00a0", " ")
        .replace("\xa0", " ")
        .replace("•", "·")
        .replace("\u2022", "·")
    )
    return _WHITESPACE_RE.sub(" ", text).strip()


def _clean_published_at(text: str) -> str:
    t = _normalize_text(text)
    return t.lstrip("·").strip()


def _looks_like_published_at(text: str) -> bool:
    t = _clean_published_at(text)
    if not t:
        return False
    # 过滤视频时长（如 01:21）
    if ":" in t:
        return False
    if any(k in t for k in _TIME_KEYWORDS):
        return True
    return any(p.match(t) for p in _DATE_PATTERNS)


def _clean_nickname(text: str) -> str:
    t = _normalize_text(text)
    if t.startswith("@"):
        t = t[1:].strip()
    return t


def _digits_only(text: str) -> str:
    if not text:
        return ""
    return re.sub(r"\D+", "", text)


def _extract_phone_number(text: str) -> str:
    digits = _digits_only(text)
    match = _PHONE_RE.search(digits)
    return match.group(0) if match else ""


def _extract_gender(text: str) -> str:
    normalized = _normalize_text(text)
    if not normalized:
        return ""
    match = _GENDER_RE.search(normalized)
    return match.group("gender") if match else ""


def _extract_region(text: str) -> str:
    if not text:
        return ""
    for label in _REGION_LABELS:
        match = re.search(rf"{re.escape(label)}[:：]\s*([^\n]+)", text)
        if match:
            return match.group(1).strip()
    return ""


def _digit_candidate_sort_key(digits: str) -> Tuple[int, int, str]:
    normalized = _digits_only(digits)
    preferred = 1 if 2 <= len(normalized) <= 6 else 0
    return (preferred, len(normalized), normalized)


def _build_phone_result(phone: str, source: str) -> Dict[str, str]:
    normalized_phone = _extract_phone_number(phone)
    if not normalized_phone:
        return {}
    return {
        "author_phone_number": normalized_phone,
        "author_phone_source": source,
    }


def _pick_phone_from_digit_candidates(
    candidates: Sequence[str],
    source: str,
    cover_group: str = "",
) -> Dict[str, str]:
    for candidate in candidates:
        phone_info = _build_phone_result(candidate, source)
        if phone_info:
            phone_info["author_pinned_cover_digits"] = _digits_only(candidate)
            if cover_group:
                phone_info["author_pinned_cover_group"] = cover_group
            return phone_info
    return {}


def _extract_json_payload(text: str) -> Dict[str, str]:
    if not text:
        return {}
    text = text.strip()
    text = text.replace("```json", "").replace("```JSON", "").replace("```", "").strip()
    try:
        obj = json.loads(text)
        return obj if isinstance(obj, dict) else {}
    except Exception:
        pass

    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        return {}
    try:
        obj = json.loads(match.group(0))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _is_self_profile_url(profile_url: str) -> bool:
    if not profile_url:
        return False
    lowered = profile_url.lower()
    return "/user/self" in lowered or "from_nav=1" in lowered


def _contains_cjk(text: str) -> bool:
    if not text:
        return False
    return bool(re.search(r"[\u4e00-\u9fff]", text))


def _is_low_quality_title(text: str) -> bool:
    t = _normalize_text(text)
    if not t:
        return True
    if _DURATION_RE.match(t):
        return True
    if re.fullmatch(r"(?:图文\s*)?\d+(?:\.\d+)?万?", t):
        return True
    if re.fullmatch(r"(?:图文\s*)?\d{1,2}:\d{2}(?:\s+\d+(?:\.\d+)?万?)?", t):
        return True
    if re.fullmatch(r"\d{1,2}:\d{2}\s+\d+(?:\.\d+)?万?", t):
        return True
    if t in {"图文", "视频", "笔记"}:
        return True
    if t.startswith("相关搜索 "):
        return True
    if t.startswith("@") and len(t) <= 20:
        return True
    if not _contains_cjk(t) and len(t) <= 12:
        return True
    return False


def _looks_like_age_line(text: str) -> bool:
    t = _normalize_text(text)
    return bool(re.fullmatch(r"\d{1,3}岁", t))


def _looks_like_location_line(text: str) -> bool:
    t = _normalize_text(text)
    if not t:
        return False
    return bool("·" in t and len(t) <= 20 and _contains_cjk(t))


def _looks_like_gender_only_line(text: str) -> bool:
    t = _normalize_text(text)
    return t in {"男", "女"}


def _is_bio_blocked_line(text: str, blocked: Set[str]) -> bool:
    line = _normalize_text(text)
    if not line:
        return True
    if line in blocked:
        return True
    if line.startswith("置顶"):
        return True
    if line.startswith("作品") or line.startswith("合集"):
        return True
    if line.startswith("下载电脑客户端"):
        return True
    if line in {"下载", "客户端", "充值", "通知", "投稿", "分享主页", "关注", "私信"}:
        return True
    if _looks_like_age_line(line):
        return True
    if _looks_like_location_line(line):
        return True
    if _looks_like_gender_only_line(line):
        return True
    if re.fullmatch(r"\d+(?:\.\d+)?万?", line):
        return True
    return False


def _looks_like_nickname(text: str) -> bool:
    t = _clean_nickname(text)
    if not t:
        return False
    if len(t) > 30:
        return False
    # 过滤视频时长（如 01:21）
    if ":" in t:
        return False
    if _looks_like_published_at(t):
        return False
    if "http://" in t or "https://" in t:
        return False
    return True


def _parse_nickname_and_time(text: str) -> Dict[str, Optional[str]]:
    """从一段文本里同时解析 nickname / published_at（兼容“@昵称 · 时间”或拆分节点的场景）"""
    t = _normalize_text(text)
    if not t:
        return {"nickname": None, "published_at": None}

    parts = [p.strip() for p in t.split("·") if p.strip()]
    nickname: Optional[str] = None
    published_at: Optional[str] = None

    for part in parts or [t]:
        if not published_at and _looks_like_published_at(part):
            published_at = _clean_published_at(part)
            continue

        if nickname:
            continue

        if _looks_like_nickname(part) or "@" in part:
            candidate = _clean_nickname(part)
            if candidate and not _looks_like_published_at(candidate):
                nickname = candidate

    return {"nickname": nickname, "published_at": published_at}


def _extract_video_id_from_text(text: str) -> Optional[str]:
    if not text:
        return None
    match = _VIDEO_ID_RE.search(text)
    if match:
        return match.group(1)
    return None


def _normalize_video_url(href: str) -> Optional[str]:
    if not href:
        return None
    href = href.strip()
    if href.startswith("//"):
        href = f"https:{href}"
    elif href.startswith("/"):
        href = f"https://www.douyin.com{href}"

    video_id = _extract_video_id_from_text(href)
    if video_id:
        return f"https://www.douyin.com/video/{video_id}"

    if href.startswith("http://") or href.startswith("https://"):
        return href
    return None


class DouyinScraper:
    """抖音搜索爬虫"""

    def __init__(self):
        self.collected_data: Set[str] = set()

    async def _get_waterfall_item_ids(self, page: Page) -> Set[str]:
        selectors = [
            '#waterFallScrollContainer [id^="waterfall_item_"]',
            '[id^="waterfall_item_"]',
        ]
        for sel in selectors:
            try:
                ids = await page.eval_on_selector_all(sel, "els => els.map(e => e.id).filter(Boolean)")
                if ids:
                    return set(ids)
            except Exception:
                continue
        return set()

    async def _blur_active_element(self, page: Page) -> None:
        try:
            await page.evaluate("() => document.activeElement && document.activeElement.blur && document.activeElement.blur()")
        except Exception:
            return

    async def search_keyword(
        self,
        keyword: str,
        include_author_profile: bool = False,
        include_author_ip_location: bool = False,
    ) -> List[Dict[str, str]]:
        try:
            logger.info(f"开始搜索关键词: {keyword}")
            # 去重只应在一次任务内生效，避免跨关键词/重复提交导致“采集为0”
            self.collected_data.clear()
            page = await browser_manager.get_page()

            await self.clear_search_input(page)
            login_required = await captcha_solver.check_login_required(page)
            if login_required:
                raise Exception("需要登录抖音账号")

            search_url = config.get_search_url(keyword)
            logger.info(f"导航到搜索页面: {search_url}")
            await browser_manager.goto_page(search_url, wait_until="load", timeout=60000)
            await browser_manager.random_delay()

            captcha_success = await captcha_solver.detect_and_solve_captcha(page)
            if not captcha_success:
                raise Exception("验证码处理失败")

            await self.wait_for_search_results(page)
            await self.apply_latest_filter(page)

            all_results: List[Dict[str, str]] = []
            page_count = 0
            while page_count < config.MAX_PAGES:
                logger.info(f"采集第 {page_count + 1} 页数据")
                page_results = await self.scrape_current_page(page)
                all_results.extend(page_results)

                # “翻页”本质是向下滚动触发懒加载：不依赖卡片数量/scrollHeight（可能虚拟列表不变），强制滚动到下一屏
                if page_count < config.MAX_PAGES - 1:
                    moved = await self.next_page(page)
                    if not moved:
                        logger.info("滚动后未检测到新内容，可能已到底，提前结束")
                        break
                    await browser_manager.random_delay(1, 2)
                page_count += 1

            if include_author_profile and all_results:
                all_results = await self.enrich_author_profiles(
                    page,
                    all_results,
                    include_ip_location=include_author_ip_location,
                )
            logger.info(f"搜索完成，共采集到 {len(all_results)} 条数据")
            return all_results
        except Exception as e:
            logger.error(f"搜索关键词失败: {keyword}, 错误: {e}")
            raise

    async def wait_for_search_results(self, page: Page):
        try:
            await page.wait_for_selector('#waterFallScrollContainer', timeout=config.BROWSER_TIMEOUT)
            await browser_manager.random_delay(2, 4)
            await page.wait_for_selector('.search-result-card', timeout=config.BROWSER_TIMEOUT)
            logger.info("搜索结果加载完成")
        except Exception as e:
            logger.error(f"等待搜索结果超时: {e}")
            if await page.query_selector('iframe[src*="verifycenter"]'):
                captcha_success = await captcha_solver.detect_and_solve_captcha(page)
                if not captcha_success:
                    raise Exception("验证码处理失败")
                await page.wait_for_selector('.search-result-card', timeout=15000)
            else:
                raise

    async def apply_latest_filter(self, page: Page):
        try:
            logger.info("应用最新发布筛选...")
            filter_button = await page.wait_for_selector('.jjU9T0dQ', timeout=10000)
            await filter_button.hover()
            await browser_manager.random_delay(1, 2)
            await page.wait_for_selector('.AZGfZJ4J', timeout=5000)
            latest_button = page.locator('span[data-index1="0"][data-index2="1"]')
            await latest_button.click()
            await browser_manager.random_delay(2, 4)
            logger.info("最新发布筛选应用成功")
        except Exception as e:
            logger.error(f"应用筛选失败: {e}")

    async def clear_search_input(self, page: Page):
        try:
            logger.info("清空搜索输入框...")
            search_input = await page.wait_for_selector('input[type="search"], input[placeholder*="搜索"]', timeout=10000)
            await search_input.click()
            await search_input.fill("")
            await browser_manager.random_delay(0.5, 1)
        except Exception as e:
            logger.warning(f"清空搜索输入框失败: {e}")

    async def scrape_current_page(self, page: Page) -> List[Dict[str, str]]:
        results: List[Dict[str, str]] = []
        try:
            await page.wait_for_selector('#waterFallScrollContainer', timeout=config.BROWSER_TIMEOUT)
            await page.wait_for_selector(
                '.search-result-card, [data-e2e="search_result_card"], div[class*="Card"]',
                timeout=config.BROWSER_TIMEOUT
            )
            await browser_manager.random_delay(2, 3)

            selectors = [
                '.search-result-card',
                '[data-e2e="search_result_card"]',
                '.OzFRcJWs',
                '.DYVideoContainer',
                'div[class*="Card"]',
                'div[data-e2e*="card"]'
            ]

            all_cards = []
            for selector in selectors:
                cards = await page.query_selector_all(selector)
                if cards:
                    logger.info(f"选择器 '{selector}' 找到 {len(cards)} 个元素")
                    all_cards.extend(cards)
                    break

            if not all_cards:
                logger.info("未找到卡片，尝试直接查找标题元素")
                all_cards = await page.query_selector_all('.d1M9CJkV, [class*="title"], [class*="Title"]')

            unique_cards = []
            seen_cards = set()
            for card in all_cards:
                cid = id(card)
                if cid not in seen_cards:
                    seen_cards.add(cid)
                    unique_cards.append(card)

            logger.info(f"当前页面找到 {len(unique_cards)} 个搜索结果")

            for card in unique_cards:
                item = await self.extract_item(card)
                if item and item.get("title"):
                    dedup_key = f"{item.get('title')}|{item.get('nickname')}"
                    if dedup_key not in self.collected_data:
                        results.append(item)
                        self.collected_data.add(dedup_key)

            logger.info(f"当前页面采集到 {len(results)} 条新数据")
            return results
        except Exception as e:
            logger.error(f"采集当前页面数据失败: {e}")
            return await self.scrape_current_page_fallback(page)

    async def extract_item(self, card) -> Optional[Dict[str, str]]:
        """提取标题、用户昵称、发布时间"""
        title: Optional[str] = None
        title_selectors = [
            '.d1M9CJkV',
            '.BjLsdJMi',  # 新版标题（web.txt）
            '.vqtFIVjM',  # 另一版标题（旧 web.txt）
            '[class*="title"]',
            '[class*="Title"]',
            '.Q13_HEtf',  # 搜索结果卡片标题（新版类名）
            'h1', 'h2', 'h3', 'h4',
            'a[title]',
            'span[class*="text"]'
        ]
        for sel in title_selectors:
            try:
                el = await card.query_selector(sel)
                if el:
                    text = await el.inner_text()
                    if text and text.strip() and len(text.strip()) > 3:
                        candidate = text.strip()
                        if _is_low_quality_title(candidate):
                            continue
                        title = candidate
                        break
            except Exception:
                continue
        if not title:
            title = await self.extract_title_by_content(card)
        if title and _is_low_quality_title(title):
            title = None
        if not title:
            return None

        nickname = await self.extract_nickname(card)
        published_at = await self.extract_published_at(card)
        video_url = await self.extract_video_url(card)
        author_profile_url = await self.extract_author_profile_url(card)
        video_id = _extract_video_id_from_text(video_url or "")
        if not video_id:
            video_id = await self.extract_video_id(card)
            if video_id and not video_url:
                video_url = f"https://www.douyin.com/video/{video_id}"
        if not nickname or not published_at:
            fallback = await self.extract_author_time_by_content(card)
            nickname = nickname or fallback.get("nickname")
            published_at = published_at or fallback.get("published_at")
        return {
            "title": title,
            "nickname": nickname or "",
            "published_at": published_at or "",
            "video_url": video_url or "",
            "video_id": video_id or "",
            "author_profile_url_hint": author_profile_url or "",
        }

    async def extract_author_profile_url(self, card) -> Optional[str]:
        selectors = [
            'a[href*="/user/"]',
            '[data-e2e="search-user-avatar"]',
        ]
        candidates: List[str] = []
        for sel in selectors:
            try:
                anchors = await card.query_selector_all(sel)
            except Exception:
                continue
            for anchor in anchors:
                try:
                    href = await anchor.get_attribute("href")
                except Exception:
                    href = None
                profile_url = self.normalize_profile_url(href or "")
                if not profile_url or "/user/" not in profile_url or _is_self_profile_url(profile_url):
                    continue
                if profile_url not in candidates:
                    candidates.append(profile_url)
        if not candidates:
            return None
        candidates.sort(key=len)
        return candidates[0]

    async def extract_video_url(self, card) -> Optional[str]:
        selectors = [
            'a[href*="/video/"]',
            'a[href*="/note/"]',
            'a[href*="modal_id="]',
            'a[href*="aweme_id="]',
        ]
        for sel in selectors:
            try:
                anchors = await card.query_selector_all(sel)
            except Exception:
                continue
            for anchor in anchors:
                try:
                    href = await anchor.get_attribute("href")
                except Exception:
                    href = None
                normalized = _normalize_video_url(href or "")
                if normalized and "/video/" in normalized:
                    return normalized

        try:
            anchors = await card.query_selector_all("a")
        except Exception:
            anchors = []
        for anchor in anchors:
            try:
                href = await anchor.get_attribute("href")
            except Exception:
                href = None
            normalized = _normalize_video_url(href or "")
            if normalized and "/video/" in normalized:
                return normalized

        try:
            html = await card.inner_html()
        except Exception:
            html = ""
        video_id = _extract_video_id_from_text(html)
        if video_id:
            return f"https://www.douyin.com/video/{video_id}"
        return None

    async def extract_video_id(self, card) -> Optional[str]:
        attrs = [
            "data-aweme-id",
            "data-e2e-aweme-id",
            "data-id",
            "data-video-id",
        ]
        for attr in attrs:
            try:
                value = await card.get_attribute(attr)
            except Exception:
                value = None
            video_id = _extract_video_id_from_text(value or "") or (value.strip() if value and value.strip().isdigit() else None)
            if video_id:
                return video_id

        try:
            text = await card.inner_text()
        except Exception:
            text = ""
        return _extract_video_id_from_text(text)

    async def extract_nickname(self, card) -> Optional[str]:
        selectors = [
            '.VikzymRj',  # 新版作者昵称（web.txt）
            '.Yw1ttXGj .YebDknhI',  # 新版作者行（包含@与昵称）
            '.i1udsuGn',  # 旧版作者昵称
            '.WldPmwm5',  # 新版作者昵称（web.txt 另一种结构）
            '.ZZUGohYq',
            '[class*="Nick"]',
            '[data-e2e*="user"]',
            '.uBfaS6Hq .ZZUGohYq',
            '[data-e2e="search-user-avatar"] + *',
            '.VqGyTjMv',  # 新版作者昵称
            '.wQmTGKZt span:last-child'
        ]
        for sel in selectors:
            try:
                el = await card.query_selector(sel)
                if el:
                    text = await el.inner_text()
                    parsed = _parse_nickname_and_time(text)
                    if parsed.get("nickname"):
                        return parsed["nickname"]
                    candidate = _clean_nickname(text)
                    if candidate and _looks_like_nickname(candidate):
                        return candidate
            except Exception:
                continue
        try:
            author = await card.get_attribute('data-author')
            if author:
                return author.strip().lstrip('@')
        except Exception:
            pass
        return None

    async def extract_published_at(self, card) -> Optional[str]:
        selectors = [
            '.wTD2qIyI',  # 新版时间（web.txt）
            '.Yw1ttXGj > span:last-child',  # 新版作者行最后一个span
            '.dO8W7uoF',  # 新版时间（web.txt 另一种结构）
            '.RY_wFBXl > span:last-child',  # 新版作者行最后一个span（另一种结构）
            '.Dp8LSWfW',
            '[class*="time"]',
            'time',
            '.uBfaS6Hq span:last-child',
            '.eK1bT2_i',
            '.nyZkyKb_ span:last-child'
        ]
        for sel in selectors:
            try:
                el = await card.query_selector(sel)
                if el:
                    text = await el.inner_text()
                    parsed = _parse_nickname_and_time(text)
                    if parsed.get("published_at"):
                        return parsed["published_at"]
                    candidate = _clean_published_at(text)
                    if candidate and _looks_like_published_at(candidate):
                        return candidate
            except Exception:
                continue
        return None

    async def extract_title_by_content(self, card) -> Optional[str]:
        """兜底：按内容挑最长的文本段作为标题"""
        try:
            texts = []
            nodes = await card.query_selector_all("*")
            for node in nodes:
                try:
                    txt = await node.inner_text()
                except Exception:
                    continue
                if not txt:
                    continue
                t = _normalize_text(txt)
                # 排除过短，避免“图文/赞/时长”等误判
                if len(t) < 4:
                    continue
                # 排除视频时长（如 00:37）
                if _DURATION_RE.match(t):
                    continue
                # 排除纯数值（点赞/观看数等，如 458 / 56.1万）
                if _METRIC_RE.match(t):
                    continue
                # 排除“作者行”或“纯时间”
                parsed = _parse_nickname_and_time(t)
                if parsed.get("published_at") and ("@" in t or parsed.get("nickname")):
                    continue
                if _looks_like_published_at(t):
                    continue

                # 太长的文本截断参与排序（避免某些节点把整张卡片文本拼起来）
                if len(t) > 400:
                    t = t[:400]
                texts.append(t)
            if not texts:
                return None
            texts.sort(key=len, reverse=True)
            return texts[0][:200]
        except Exception:
            return None

    async def extract_author_time_by_content(self, card) -> Dict[str, Optional[str]]:
        """兜底：从作者行文本拆分昵称与时间"""
        result = {"nickname": None, "published_at": None}
        try:
            candidates = await card.query_selector_all(
                ".Yw1ttXGj, .YebDknhI, .VikzymRj, .wTD2qIyI, .RY_wFBXl, .IvLiGVmV, .WldPmwm5, .dO8W7uoF, .nyZkyKb_, .uBfaS6Hq, [class*='Nick'], [class*='author'], [class*='User'], [class*='user']"
            )
            using_broad_scan = False
            if not candidates:
                candidates = await card.query_selector_all("div, span")
                using_broad_scan = True
            for el in candidates:
                try:
                    txt = await el.inner_text()
                except Exception:
                    continue
                if not txt:
                    continue
                t = _normalize_text(txt)
                if len(t) > 80:
                    continue

                parsed = _parse_nickname_and_time(t)
                if not result["published_at"] and parsed.get("published_at"):
                    result["published_at"] = parsed["published_at"]

                if not result["nickname"] and parsed.get("nickname"):
                    # 广泛扫描时更保守，避免把“图文/赞/观看数”等误判为昵称
                    if using_broad_scan and "@" not in t:
                        continue
                    result["nickname"] = parsed["nickname"]
                if result["nickname"] and result["published_at"]:
                    break
        except Exception:
            pass
        return result

    def normalize_profile_url(self, href: str) -> str:
        if not href:
            return ""
        href = href.strip()
        if href.startswith("//"):
            return f"https:{href}"
        if href.startswith("/"):
            return f"{config.DOUYIN_BASE_URL}{href}"
        if href.startswith("http://") or href.startswith("https://"):
            return href
        return ""

    def parse_user_search_candidate(self, text: str, href: str) -> Optional[Dict[str, str]]:
        normalized = _normalize_text(text)
        if not normalized:
            return None
        profile_url = self.normalize_profile_url(href)
        if "/user/" not in profile_url:
            return None
        if _is_self_profile_url(profile_url):
            return None

        lines = [line.strip() for line in text.splitlines() if line and line.strip()]
        if not lines:
            return None

        author_nickname = _clean_nickname(lines[0])
        if not author_nickname:
            return None
        if author_nickname in {"我的", "我", "自己"}:
            return None

        certification = ""
        if "认证徽章" in lines:
            idx = lines.index("认证徽章")
            if idx + 1 < len(lines):
                certification = lines[idx + 1]

        follow_status = ""
        for marker in ("相互关注", "已关注", "关注"):
            if marker in lines:
                follow_status = marker
                break

        douyin_id = ""
        liked_count = ""
        followers_count = ""
        metrics_match = re.search(
            r"抖音号[:：]\s*(?P<douyin_id>.+?)(?P<liked>\d+(?:\.\d+)?万?)获赞(?P<followers>\d+(?:\.\d+)?万?)粉丝",
            normalized,
        )
        if metrics_match:
            douyin_id = metrics_match.group("douyin_id").strip()
            liked_count = metrics_match.group("liked")
            followers_count = metrics_match.group("followers")

        gender = _extract_gender("\n".join(lines[:8]))
        region = _extract_region(text)

        blocked = {
            author_nickname,
            "认证徽章",
            certification,
            follow_status,
            "分享主页",
            "关注",
            "已关注",
            "相互关注",
        }
        bio = ""
        for line in lines[1:]:
            if line in blocked:
                continue
            if line.startswith("抖音号"):
                continue
            if line.endswith("粉丝") and "获赞" in line:
                continue
            bio = line
            break

        if not (douyin_id or liked_count or followers_count or certification or bio):
            return None

        return {
            "author_nickname": author_nickname,
            "author_profile_url": profile_url,
            "author_bio": bio,
            "author_douyin_id": douyin_id,
            "author_liked_count": liked_count,
            "author_followers_count": followers_count,
            "author_certification": certification,
            "author_follow_status": follow_status,
            "author_gender": gender,
            "author_region": region,
        }

    def pick_best_author_candidate(
        self,
        target_nickname: str,
        candidates: List[Dict[str, str]],
    ) -> Optional[Dict[str, str]]:
        if not candidates:
            return None
        target = _clean_nickname(target_nickname).lower()
        if not target:
            target = ""

        def score(candidate: Dict[str, str]) -> Tuple[int, int, int, int, int]:
            profile_url = candidate.get("author_profile_url", "")
            if _is_self_profile_url(profile_url):
                return (-1000, 0, 0, 0, 0)

            name = _clean_nickname(candidate.get("author_nickname", "")).lower()
            exact = 1 if target and name == target else 0
            partial = 1 if target and name and (target in name or name in target) else 0
            has_metrics = 1 if candidate.get("author_followers_count") or candidate.get("author_liked_count") else 0
            has_douyin_id = 1 if candidate.get("author_douyin_id") else 0
            has_bio = 1 if candidate.get("author_bio") else 0
            return (exact, partial, has_metrics, has_douyin_id, has_bio)

        ranked = sorted(candidates, key=score, reverse=True)
        best = ranked[0]
        if score(best)[0] < 0:
            return None
        return best

    def parse_author_profile_page(
        self,
        body_text: str,
        fallback_nickname: str = "",
        profile_url: str = "",
    ) -> Dict[str, str]:
        lines = [line.strip() for line in body_text.splitlines() if line and line.strip()]
        result = {
            "author_profile_url": profile_url,
        }

        metrics_match = re.search(
            r"关注\s*(?P<following>\d+(?:\.\d+)?万?)\s*粉丝\s*(?P<followers>\d+(?:\.\d+)?万?)\s*获赞\s*(?P<liked>\d+(?:\.\d+)?万?)",
            body_text,
        )
        if metrics_match:
            result["author_following_count"] = metrics_match.group("following")
            result["author_followers_count"] = metrics_match.group("followers")
            result["author_liked_count"] = metrics_match.group("liked")

        douyin_match = re.search(r"抖音号[:：]\s*([^\n]+)", body_text)
        if douyin_match:
            result["author_douyin_id"] = douyin_match.group(1).strip()

        ip_match = re.search(r"IP属地[:：]\s*([^\n]+)", body_text)
        if ip_match:
            result["author_ip_location"] = ip_match.group(1).strip()
            result["author_region"] = ip_match.group(1).strip()

        gender = _extract_gender("\n".join(lines[:18]))
        if gender:
            result["author_gender"] = gender

        region = _extract_region(body_text)
        if region and not result.get("author_region"):
            result["author_region"] = region

        certification = ""
        nickname = fallback_nickname
        if fallback_nickname and fallback_nickname in lines:
            idx = lines.index(fallback_nickname)
            if idx + 2 < len(lines) and lines[idx + 1] == "认证徽章":
                certification = lines[idx + 2]
        if certification:
            result["author_certification"] = certification

        bio_anchor = None
        for marker in ("IP属地：", "IP属地:", "抖音号：", "抖音号:"):
            for idx, line in enumerate(lines):
                if line.startswith(marker):
                    bio_anchor = idx
                    break
            if bio_anchor is not None:
                break

        if bio_anchor is not None:
            blocked = {
                fallback_nickname,
                certification,
                "分享主页",
                "关注",
                "私信",
                "作品",
                "合集",
                "短剧",
                "搜索 Ta 的作品",
                "日期筛选",
                "推荐",
                "喜欢",
                "更多",
            }
            more_idx = None
            for idx, line in enumerate(lines[bio_anchor + 1:], start=bio_anchor + 1):
                if line == "更多":
                    more_idx = idx
                    break

            if more_idx is not None:
                bio_lines: List[str] = []
                for line in lines[more_idx + 1:]:
                    if _is_bio_blocked_line(line, blocked):
                        if bio_lines:
                            break
                        continue
                    bio_lines.append(line)
                if bio_lines:
                    result["author_bio"] = " ".join(bio_lines)

            if not result.get("author_bio"):
                for line in lines[bio_anchor + 1:]:
                    if _is_bio_blocked_line(line, blocked):
                        continue
                    result["author_bio"] = line
                    break

        bio_phone = _extract_phone_number(result.get("author_bio", ""))
        if bio_phone:
            result.update(_build_phone_result(bio_phone, "author_bio"))

        if nickname:
            result["author_nickname"] = nickname
        return {k: v for k, v in result.items() if isinstance(v, str) and v.strip()}

    async def expand_author_profile_bio(self, page: Page) -> None:
        locator = page.get_by_text("更多", exact=True).first
        try:
            if await locator.count() > 0 and await locator.is_visible():
                try:
                    await locator.locator("xpath=..").click(timeout=2000)
                except Exception:
                    await locator.click(timeout=2000)
                await page.wait_for_timeout(1200)
        except Exception:
            return

    def _image_to_png_bytes(self, image: Image.Image) -> bytes:
        buffer = BytesIO()
        image.save(buffer, format="PNG")
        return buffer.getvalue()

    def _build_cover_ocr_variants(self, image_bytes: bytes) -> List[bytes]:
        variants: List[bytes] = [image_bytes]
        try:
            image = Image.open(BytesIO(image_bytes)).convert("RGB")
            width, height = image.size
            for left_ratio, top_ratio, right_ratio, bottom_ratio in _COVER_CROP_RATIOS:
                cropped = image.crop(
                    (
                        int(width * left_ratio),
                        int(height * top_ratio),
                        int(width * right_ratio),
                        int(height * bottom_ratio),
                    )
                )
                gray = ImageOps.grayscale(cropped)
                enlarged = gray.resize((max(gray.width * 4, 1), max(gray.height * 4, 1)))
                autocontrast = ImageOps.autocontrast(enlarged)
                high_contrast = ImageEnhance.Contrast(autocontrast).enhance(2.8)
                sharpened = ImageEnhance.Sharpness(high_contrast).enhance(2.0)
                binary_140 = sharpened.point(lambda pixel: 0 if pixel < 140 else 255).convert("L")
                binary_170 = sharpened.point(lambda pixel: 0 if pixel < 170 else 255).convert("L")
                inverted = ImageOps.invert(binary_140.convert("L"))
                variants.extend(
                    [
                        self._image_to_png_bytes(cropped),
                        self._image_to_png_bytes(autocontrast),
                        self._image_to_png_bytes(high_contrast),
                        self._image_to_png_bytes(sharpened),
                        self._image_to_png_bytes(binary_140),
                        self._image_to_png_bytes(binary_170),
                        self._image_to_png_bytes(inverted),
                    ]
                )
        except Exception as exc:
            logger.debug("构建置顶封面 OCR 变体失败: %s", exc)
        return variants

    def _qwen_digit_candidates(self, image_bytes: bytes) -> List[str]:
        api_key = config.DASHSCOPE_API_KEY.strip()
        if not api_key:
            logger.warning("未配置 DASHSCOPE_API_KEY，无法执行手机号视觉识别")
            return []
        try:
            image_b64 = base64.b64encode(image_bytes).decode("utf-8")
            prompt = (
                "你在做抖音视频封面手机号识别。"
                "图片可能是单个视频封面，也可能是按从左到右拼接的三个置顶封面。"
                "请只做数字识别，不要猜测、不补全。"
                "只输出 JSON，不要输出 Markdown，不要解释。"
                "JSON 格式必须是："
                '{"digits":"按从左到右、从上到下识别到的全部数字；没有则为空字符串",'
                '"phone_number":"如果能明确识别出完整11位中国大陆手机号则填写，否则为空字符串"}'
            )
            response = requests.post(
                f"{config.get_dashscope_base_url().rstrip('/')}/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": config.AUTHOR_PHONE_VLM_MODEL,
                    "messages": [
                        {
                            "role": "user",
                            "content": [
                                {
                                    "type": "image_url",
                                    "image_url": {
                                        "url": f"data:image/png;base64,{image_b64}",
                                    },
                                },
                                {
                                    "type": "text",
                                    "text": prompt,
                                },
                            ],
                        }
                    ],
                    "temperature": 0,
                },
                timeout=config.AUTHOR_PHONE_VLM_TIMEOUT,
            )
            response.raise_for_status()
            payload = response.json()
            content = (
                (((payload.get("choices") or [{}])[0].get("message") or {}).get("content"))
                or ""
            )
            if isinstance(content, list):
                content = " ".join(
                    part.get("text", "") if isinstance(part, dict) else str(part)
                    for part in content
                )
            result = _extract_json_payload(str(content))
            candidates: List[str] = []
            for key in ("phone_number", "digits"):
                digits = _digits_only(str(result.get(key) or ""))
                if digits and digits not in candidates:
                    candidates.append(digits)
            return candidates
        except Exception as exc:
            logger.debug("Qwen 手机号视觉识别失败: %s", exc)
            return []

    def _ocr_cover_digit_candidates(self, image_bytes: bytes) -> List[str]:
        candidates: List[str] = []
        for digits in self._qwen_digit_candidates(image_bytes):
            if not digits or digits in candidates:
                continue
            candidates.append(digits)
        candidates.sort(key=_digit_candidate_sort_key, reverse=True)
        return candidates[:3]

    async def find_pinned_video_ids(self, page: Page, limit: int = 3) -> List[str]:
        script = """
        (limit) => {
          const seen = new Set();
          const ids = [];
          const extractId = (href) => {
            if (!href) return "";
            const match = href.match(/(?:\\/video\\/|\\/note\\/|modal_id=|aweme_id=)(\\d{8,25})/);
            return match ? match[1] : "";
          };
          const pushAnchor = (anchor) => {
            if (!anchor) return;
            const href = anchor.getAttribute("href") || anchor.href || "";
            const videoId = extractId(href);
            if (!videoId || seen.has(videoId)) return;
            const rect = anchor.getBoundingClientRect();
            if (rect.width < 60 || rect.height < 60) return;
            seen.add(videoId);
            ids.push(videoId);
          };

          const nodes = Array.from(document.querySelectorAll("body *"));
          for (const node of nodes) {
            const text = (node.textContent || "").trim();
            if (!text || !text.includes("置顶")) continue;
            const directAnchor = node.closest('a[href*="/video/"], a[href*="/note/"]');
            if (directAnchor) {
              pushAnchor(directAnchor);
            } else {
              const scope = node.closest("article, li, section, div");
              if (scope) {
                pushAnchor(scope.querySelector('a[href*="/video/"], a[href*="/note/"]'));
              }
            }
            if (ids.length >= limit) break;
          }
          return ids;
        }
        """
        try:
            video_ids = await page.evaluate(script, limit)
            return [item for item in video_ids if isinstance(item, str) and item.strip()]
        except Exception as exc:
            logger.debug("查找置顶作品失败: %s", exc)
            return []

    def _stitch_images_horizontally(self, images: Sequence[bytes]) -> bytes:
        opened_images: List[Image.Image] = []
        try:
            for image_bytes in images:
                opened_images.append(Image.open(BytesIO(image_bytes)).convert("RGB"))
            if not opened_images:
                return b""

            max_height = max(image.height for image in opened_images)
            normalized_images: List[Image.Image] = []
            for image in opened_images:
                if image.height == max_height:
                    normalized_images.append(image)
                    continue
                scaled_width = max(1, int(image.width * max_height / image.height))
                normalized_images.append(image.resize((scaled_width, max_height)))

            total_width = sum(image.width for image in normalized_images)
            canvas = Image.new("RGB", (total_width, max_height), color=(255, 255, 255))
            offset_x = 0
            for image in normalized_images:
                canvas.paste(image, (offset_x, 0))
                offset_x += image.width
            return self._image_to_png_bytes(canvas)
        finally:
            for image in opened_images:
                try:
                    image.close()
                except Exception:
                    pass

    async def extract_cover_image_bytes(self, cover) -> Dict[str, bytes]:
        captures: Dict[str, bytes] = {}
        try:
            img = await cover.query_selector("img")
        except Exception:
            img = None

        if img:
            try:
                await img.scroll_into_view_if_needed()
                await asyncio.sleep(0.2)
                captures["image"] = await img.screenshot()
            except Exception as exc:
                logger.debug("截取封面 img 失败，退回卡片截图: %s", exc)

        try:
            await cover.scroll_into_view_if_needed()
            await asyncio.sleep(0.2)
            captures["card"] = await cover.screenshot()
        except Exception:
            return captures
        return captures

    async def extract_phone_from_pinned_video_covers(self, page: Page) -> Dict[str, str]:
        if not config.AUTHOR_PHONE_OCR_ENABLED:
            return {}

        pinned_video_ids = await self.find_pinned_video_ids(page, limit=config.AUTHOR_PINNED_COVER_LIMIT)
        if not pinned_video_ids:
            return {}

        cover_capture_groups: List[Dict[str, bytes]] = []
        used_video_ids: List[str] = []
        for video_id in pinned_video_ids[: config.AUTHOR_PINNED_COVER_LIMIT]:
            cover = await page.query_selector(f'a[href*="{video_id}"]')
            if not cover:
                continue
            try:
                screenshots = await self.extract_cover_image_bytes(cover)
                if not screenshots:
                    continue
                cover_capture_groups.append(screenshots)
                used_video_ids.append(video_id)
            except Exception as exc:
                logger.debug("处理置顶封面失败(video_id=%s): %s", video_id, exc)
                continue

        if not cover_capture_groups:
            return {}

        for index, captures in enumerate(cover_capture_groups):
            for capture_name, image_bytes in captures.items():
                candidates = await asyncio.to_thread(self._ocr_cover_digit_candidates, image_bytes)
                logger.info(
                    "单个置顶封面 OCR 候选(video_id=%s, capture=%s): %s",
                    used_video_ids[index],
                    capture_name,
                    candidates,
                )
                phone_info = _pick_phone_from_digit_candidates(
                    candidates,
                    "pinned_video_cover_single",
                    cover_group=str(index + 1),
                )
                if phone_info:
                    return phone_info

        if len(cover_capture_groups) >= 3:
            for capture_name in ("card", "image"):
                stitched_inputs = [captures.get(capture_name) for captures in cover_capture_groups[:3]]
                if any(image is None for image in stitched_inputs):
                    continue
                stitched_image = await asyncio.to_thread(self._stitch_images_horizontally, stitched_inputs)
                if not stitched_image:
                    continue
                candidates = await asyncio.to_thread(self._ocr_cover_digit_candidates, stitched_image)
                logger.info("拼接前三个置顶封面 OCR 候选(group=1,2,3 capture=%s): %s", capture_name, candidates)
                phone_info = _pick_phone_from_digit_candidates(
                    candidates,
                    "pinned_video_covers_stitched",
                    cover_group="1,2,3",
                )
                if phone_info:
                    return phone_info

        return {}

    async def load_author_profile_page(
        self,
        page: Page,
        profile_url: str,
        fallback_nickname: str = "",
    ) -> Dict[str, str]:
        if not profile_url:
            return {}
        await page.goto(profile_url, wait_until="domcontentloaded", timeout=60000)
        await browser_manager.random_delay(1, 2)
        captcha_success = await captcha_solver.detect_and_solve_captcha(page)
        if not captcha_success:
            raise Exception("验证码处理失败")
        await page.wait_for_timeout(1500)
        await self.expand_author_profile_bio(page)
        body_text = await page.locator("body").inner_text()
        profile_data = self.parse_author_profile_page(
            body_text,
            fallback_nickname=fallback_nickname,
            profile_url=profile_url,
        )
        if not profile_data.get("author_phone_number"):
            try:
                phone_info = await self.extract_phone_from_pinned_video_covers(page)
                if phone_info:
                    profile_data.update(phone_info)
            except Exception as exc:
                logger.warning("识别置顶封面手机号失败: %s", exc)
        return profile_data

    async def lookup_author_profile(
        self,
        page: Page,
        nickname: str,
        profile_url: str = "",
        include_ip_location: bool = False,
    ) -> Dict[str, str]:
        query = _clean_nickname(nickname)
        direct_profile_url = self.normalize_profile_url(profile_url)
        if direct_profile_url and not _is_self_profile_url(direct_profile_url):
            logger.info("直接补抓作者主页: %s", direct_profile_url)
            try:
                return await self.load_author_profile_page(
                    page,
                    direct_profile_url,
                    fallback_nickname=query,
                )
            except Exception as exc:
                logger.warning("直接补抓作者主页失败: %s, 错误: %s", direct_profile_url, exc)

        if not query:
            return {}

        search_url = f"{config.DOUYIN_BASE_URL}/search/{quote(query)}?type=user"
        logger.info("补抓作者信息: %s", query)
        await page.goto(search_url, wait_until="domcontentloaded", timeout=60000)
        await browser_manager.random_delay(1, 2)

        captcha_success = await captcha_solver.detect_and_solve_captcha(page)
        if not captcha_success:
            raise Exception("验证码处理失败")

        try:
            await page.wait_for_selector('a[href*="/user/"]', timeout=15000)
        except Exception:
            return {}

        anchors = await page.query_selector_all('a[href*="/user/"]')
        candidates: List[Dict[str, str]] = []
        for anchor in anchors[:12]:
            try:
                href = await anchor.get_attribute("href")
                text = await anchor.inner_text()
            except Exception:
                continue
            candidate = self.parse_user_search_candidate(text or "", href or "")
            if candidate:
                candidates.append(candidate)

        selected = self.pick_best_author_candidate(query, candidates)
        if not selected:
            return {}

        if selected.get("author_profile_url"):
            try:
                profile_data = await self.load_author_profile_page(
                    page,
                    selected["author_profile_url"],
                    fallback_nickname=selected.get("author_nickname", query),
                )
                selected.update(profile_data)
            except Exception as exc:
                logger.warning("补抓作者主页失败: %s, 错误: %s", query, exc)

        return selected

    async def enrich_author_profiles(
        self,
        page: Page,
        results: List[Dict[str, str]],
        include_ip_location: bool = False,
    ) -> List[Dict[str, str]]:
        authors: List[Tuple[str, str]] = []
        seen: Set[Tuple[str, str]] = set()
        for item in results:
            nickname = _clean_nickname(item.get("nickname", ""))
            profile_url = self.normalize_profile_url(item.get("author_profile_url_hint", ""))
            key = (nickname, profile_url)
            if (nickname or profile_url) and key not in seen:
                seen.add(key)
                authors.append(key)

        if not authors:
            return results

        limit = min(len(authors), max(0, config.AUTHOR_ENRICH_LIMIT))
        if limit <= 0:
            return results

        logger.info("开始补抓作者公开信息: %s 个作者（上限 %s）", len(authors), limit)
        author_map: Dict[Tuple[str, str], Dict[str, str]] = {}
        for nickname, profile_url in authors[:limit]:
            try:
                profile = await self.lookup_author_profile(
                    page,
                    nickname,
                    profile_url=profile_url,
                    include_ip_location=include_ip_location,
                )
                if profile:
                    author_map[(nickname, profile_url)] = profile
            except Exception as exc:
                logger.warning("补抓作者失败: %s (%s), 错误: %s", nickname, profile_url, exc)
            await browser_manager.random_delay(0.5, 1)

        for item in results:
            nickname = _clean_nickname(item.get("nickname", ""))
            profile_url = self.normalize_profile_url(item.get("author_profile_url_hint", ""))
            profile = author_map.get((nickname, profile_url))
            if profile:
                item.update(profile)
            item.pop("author_profile_url_hint", None)
        return results

    async def scrape_current_page_fallback(self, page: Page) -> List[Dict[str, str]]:
        results: List[Dict[str, str]] = []
        try:
            logger.info("使用备用数据采集方法")
            await page.wait_for_timeout(3000)
            title_selectors = ['.d1M9CJkV', '[class*="title"]', 'a[title]', 'span[title]', 'div[title]']
            for selector in title_selectors:
                elements = await page.query_selector_all(selector)
                for element in elements:
                    text = None
                    try:
                        text = await element.inner_text()
                    except Exception:
                        text = await element.get_attribute('title') or await element.get_attribute('aria-label')
                    if text and text.strip() and len(text.strip()) > 3:
                        text_clean = text.strip()
                        if text_clean not in self.collected_data:
                            results.append({"title": text_clean, "nickname": "", "published_at": "", "video_url": "", "video_id": ""})
                            self.collected_data.add(text_clean)
            logger.info(f"备用方法采集到 {len(results)} 条数据")
            return results
        except Exception as e:
            logger.error(f"备用采集方法也失败: {e}")
            return []

    async def check_has_more(self, page: Page) -> bool:
        """通过多次下滚判断是否还有更多内容，不再立即因提示文案停止"""
        try:
            # 兼容虚拟列表：卡片数量可能不变，但 waterfall_item 的集合会变化
            before_ids = await self._get_waterfall_item_ids(page)
            moved = await self.next_page(page)
            if not moved:
                return False
            after_ids = await self._get_waterfall_item_ids(page)
            return bool(after_ids and after_ids != before_ids)
        except Exception as e:
            logger.debug(f"检查是否有更多数据时出错: {e}")
            return True

    async def next_page(self, page: Page) -> bool:
        try:
            logger.info("翻到下一页（滚动加载）...")
            before_ids = await self._get_waterfall_item_ids(page)
            await self._blur_active_element(page)

            max_attempts = 6
            for attempt in range(1, max_attempts + 1):
                # 1) 尝试滚动窗口（部分页面用 window 作为滚动容器）
                try:
                    await page.evaluate("(ratio) => window.scrollBy(0, Math.floor(window.innerHeight * ratio))", 0.9)
                except Exception:
                    pass

                # 2) 再尝试 Space/PageDown（你原本预期的翻页方式）
                try:
                    await page.keyboard.press("Space")
                except Exception:
                    pass
                try:
                    await page.keyboard.press("PageDown")
                except Exception:
                    pass

                # 3) 兜底：鼠标滚轮（更容易命中自定义滚动容器）
                try:
                    await page.mouse.wheel(0, int(config.BROWSER_HEIGHT * 0.9))
                except Exception:
                    pass

                # 等待懒加载/虚拟列表更新
                end_time = time.monotonic() + max(2.0, float(config.SCROLL_DELAY) + 1.0)
                changed = False
                while time.monotonic() < end_time:
                    await asyncio.sleep(0.25)
                    after_ids = await self._get_waterfall_item_ids(page)
                    if after_ids and after_ids != before_ids:
                        changed = True
                        break

                if changed:
                    logger.info("翻页成功")
                    return True

                logger.debug("翻页尝试 %s/%s：未检测到新内容，继续滚动", attempt, max_attempts)

            logger.info("翻页后未检测到新内容，可能已到底")
            return False
        except Exception as e:
            logger.error(f"翻页失败: {e}")
            return False

    async def load_more_results(self, page: Page):
        try:
            # 保留为“轻量预滚动”：触发一小段下滚，帮助加载首屏更多卡片（避免一次性滚到底导致漏采）
            await self._blur_active_element(page)
            try:
                await page.evaluate("() => window.scrollBy(0, Math.floor(window.innerHeight * 0.3))")
            except Exception:
                pass
            await page.wait_for_timeout(int(max(1, config.SCROLL_DELAY) * 300))
        except Exception as e:
            logger.debug(f'加载更多结果时出错: {e}')


douyin_scraper = DouyinScraper()
