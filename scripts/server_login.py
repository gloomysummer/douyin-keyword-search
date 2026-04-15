import asyncio
from pathlib import Path

from playwright.async_api import Page, async_playwright

ROOT = Path(__file__).resolve().parents[1]
USER_DATA_DIR = ROOT / "browser_data"
STATE_FILE = ROOT / "browser_state.json"
AUTH_COOKIE_NAMES = {"sessionid", "sessionid_ss", "sid_tt", "uid_tt", "uid_tt_ss", "passport_auth_status"}


async def click_login_if_needed(page: Page) -> None:
    selectors = [
        'button[data-e2e="login-button"]',
        'text=登录',
        'text=立即登录',
        'text=扫码登录',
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
                    return text === '登录' || text === '立即登录' || text === '扫码登录';
                });
                if (target) target.click();
            }"""
        )
        await page.wait_for_timeout(1500)
    except Exception:
        return


async def wait_for_login(page, timeout_seconds: int = 300) -> bool:
    for _ in range(0, timeout_seconds, 5):
        await asyncio.sleep(5)
        try:
            title = await page.title()
            has_login_button = await page.locator('button[data-e2e="login-button"]').count() > 0
            has_user_avatar = await page.locator('[data-e2e="user-avatar"], .avatar-component').count() > 0
            html = await page.content()
            cookies = await page.context.cookies(["https://www.douyin.com"])
            cookie_names = {cookie.get("name", "") for cookie in cookies if cookie.get("name")}
            has_auth_cookie = bool(AUTH_COOKIE_NAMES & cookie_names)
            suspicious = "验证码中间页" in title or 'login_status":0' in html or 'login_status": 0' in html
            if has_user_avatar and not suspicious:
                return True
            if has_auth_cookie and not has_login_button and not suspicious:
                return True
        except Exception:
            continue
    return False


async def manual_login():
    USER_DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as p:
        print(f"正在启动浏览器，用户目录: {USER_DATA_DIR}")
        context = await p.chromium.launch_persistent_context(
            user_data_dir=str(USER_DATA_DIR),
            headless=False,
            args=[
                '--no-sandbox',
                '--disable-dev-shm-usage',
                '--disable-blink-features=AutomationControlled',
                '--window-size=1920,1080',
            ],
            viewport={'width': 1920, 'height': 1080},
            user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        )
        page = context.pages[0] if context.pages else await context.new_page()
        await page.goto('https://www.douyin.com', wait_until='domcontentloaded', timeout=60000)
        await page.wait_for_timeout(3000)
        await click_login_if_needed(page)
        print('请在 5 分钟内完成扫码/手机号登录，不要关闭浏览器。')
        ok = await wait_for_login(page)
        if not ok:
            print('未检测到稳定登录态，未导出快照。')
            await context.close()
            return 1
        await context.storage_state(path=str(STATE_FILE))
        print(f'登录成功，已导出快照: {STATE_FILE}')
        await asyncio.sleep(2)
        await context.close()
        return 0


if __name__ == '__main__':
    raise SystemExit(asyncio.run(manual_login()))
