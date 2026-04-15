import asyncio
from playwright.async_api import async_playwright

async def main():
    async with async_playwright() as p:
        print('启动浏览器...')
        user_data_dir = '/root/.openclaw/workspace/skills/douyin-keyword-search/browser_data'
        context = await p.chromium.launch_persistent_context(
            user_data_dir=user_data_dir,
            headless=False,
            args=[
                '--no-sandbox',
                '--disable-blink-features=AutomationControlled',
                '--disable-dev-shm-usage',
                '--window-size=1920,1080',
            ],
            viewport={'width': 1920, 'height': 1080},
            user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
        )
        page = context.pages[0] if context.pages else await context.new_page()
        print('访问抖音...')
        try:
            await page.route('**/*.{png,jpg,jpeg}', lambda route: route.continue_()) # Make sure images load
            await page.goto('https://www.douyin.com', wait_until='domcontentloaded', timeout=30000)
            await asyncio.sleep(5)
        except Exception as e:
            print('goto 异常:', e)
            
        print('尝试点击登录按钮...')
        try:
            await page.evaluate('''() => {
                const btns = Array.from(document.querySelectorAll('button, div, span, a'));
                const loginBtn = btns.find(b => b.textContent && b.textContent.trim() === '登录');
                if (loginBtn) loginBtn.click();
            }''')
            await asyncio.sleep(3)
        except Exception as e:
            print('点击异常:', e)

        print('保存截图 douyin_login_dialog.png')
        await page.screenshot(path='/tmp/douyin_login_dialog.png')
        
        print('等待登录 (300秒)...')
        for i in range(60):
            await asyncio.sleep(5)
            await page.screenshot(path='/tmp/douyin_login_latest.png')
            
            # 检测是否登录成功
            logged_in = await page.query_selector('.avatar-component, .user-name, [data-e2e="user-avatar"]')
            if logged_in:
                print(f'✅ 登录成功 (第{(i+1)*5}秒)')
                await asyncio.sleep(2)
                await context.close()
                return
        
        print('超时，未检测到登录')
        await context.close()

asyncio.run(main())
