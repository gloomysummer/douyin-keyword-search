import asyncio
from pathlib import Path
from typing import Optional

from playwright.async_api import Locator, Page, async_playwright


ROOT = Path(__file__).resolve().parents[1]
USER_DATA_DIR = ROOT / "browser_data"
STATE_FILE = ROOT / "browser_state.json"
ARTIFACT_DIR = ROOT / "tmp_login"
FULLSHOT = ARTIFACT_DIR / "douyin_login_full.png"
PANELSHOT = ARTIFACT_DIR / "douyin_login_panel.png"
LATEST_FULLSHOT = ARTIFACT_DIR / "douyin_login_latest_full.png"
LATEST_PANELSHOT = ARTIFACT_DIR / "douyin_login_latest_panel.png"


async def is_logged_in(page: Page) -> bool:
    try:
        title = await page.title()
        has_login_button = await page.locator('button[data-e2e="login-button"]').count() > 0
        has_user_avatar = await page.locator('[data-e2e="user-avatar"], .avatar-component, .user-name').count() > 0
        html = await page.content()
        if has_user_avatar and "验证码中间页" not in title and 'login_status":0' not in html:
            return True
        if not has_login_button and "验证码中间页" not in title and "抖音" in title:
            return True
    except Exception:
        return False
    return False


async def find_login_panel(page: Page) -> Optional[Locator]:
    selectors = [
        '[id^="login-full-panel-"]',
        '[id*="login-full-panel"]',
        '[class*="login"]',
    ]
    for selector in selectors:
        locator = page.locator(selector)
        try:
            count = await locator.count()
        except Exception:
            continue
        for index in range(min(count, 8)):
            item = locator.nth(index)
            try:
                if await item.is_visible():
                    box = await item.bounding_box()
                    if box and box["width"] > 180 and box["height"] > 180:
                        return item
            except Exception:
                continue
    return None


async def click_login_if_needed(page: Page) -> None:
    selectors = [
        'button[data-e2e="login-button"]',
        'text=登录',
        'text=立即登录',
    ]
    for selector in selectors:
        locator = page.locator(selector).first
        try:
            if await locator.is_visible():
                await locator.click(timeout=3000)
                await page.wait_for_timeout(1500)
                return
        except Exception:
            continue

    try:
        await page.evaluate(
            """() => {
                const nodes = Array.from(document.querySelectorAll('button, div, span, a'));
                const target = nodes.find(node => {
                    const text = (node.textContent || '').trim();
                    return text === '登录' || text === '立即登录';
                });
                if (target) target.click();
            }"""
        )
        await page.wait_for_timeout(1500)
    except Exception:
        return


async def save_login_screenshots(page: Page, full_path: Path, panel_path: Path) -> None:
    await page.screenshot(path=str(full_path), full_page=True)
    panel = await find_login_panel(page)
    if panel:
        await panel.screenshot(path=str(panel_path))


async def main() -> int:
    USER_DATA_DIR.mkdir(parents=True, exist_ok=True)
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)

    async with async_playwright() as p:
        context = await p.chromium.launch_persistent_context(
            user_data_dir=str(USER_DATA_DIR),
            headless=True,
            args=[
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--disable-blink-features=AutomationControlled",
                "--window-size=1920,1080",
            ],
            viewport={"width": 1920, "height": 1080},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            ),
        )
        page = context.pages[0] if context.pages else await context.new_page()

        await page.goto("https://www.douyin.com", wait_until="domcontentloaded", timeout=60000)
        await page.wait_for_timeout(4000)
        await click_login_if_needed(page)
        await save_login_screenshots(page, FULLSHOT, PANELSHOT)
        print(f"二维码截图已保存: {PANELSHOT}")

        for _ in range(0, 300, 5):
            if await is_logged_in(page):
                await context.storage_state(path=str(STATE_FILE))
                print(f"登录成功，已导出快照: {STATE_FILE}")
                await context.close()
                return 0
            await save_login_screenshots(page, LATEST_FULLSHOT, LATEST_PANELSHOT)
            await asyncio.sleep(5)

        print("等待扫码超时，未检测到登录成功。")
        await context.close()
        return 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
