import asyncio
import json
import logging
import os
import platform
import random
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

from playwright.async_api import Browser, BrowserContext, Page, async_playwright

from app.core.config import config

logger = logging.getLogger(__name__)


def _detect_system_proxy() -> Optional[str]:
    proxy = os.getenv("BROWSER_PROXY") or os.getenv("HTTPS_PROXY") or os.getenv("HTTP_PROXY") or os.getenv("ALL_PROXY")
    if proxy:
        logger.info(f"从环境变量检测到代理: {proxy}")
        return proxy

    if platform.system() == "Darwin":
        try:
            for iface in ("Wi-Fi", "Ethernet"):
                result = subprocess.run(
                    ["networksetup", "-getsecurewebproxy", iface],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                if result.returncode == 0 and "Enabled: Yes" in result.stdout:
                    info = {}
                    for line in result.stdout.strip().splitlines():
                        if ":" in line:
                            k, v = line.split(":", 1)
                            info[k.strip()] = v.strip()
                    server = info.get("Server", "")
                    port = info.get("Port", "")
                    if server and port:
                        proxy_url = f"http://{server}:{port}"
                        logger.info(f"从 {iface} 系统设置检测到代理: {proxy_url}")
                        return proxy_url
        except Exception as exc:
            logger.debug(f"检测 macOS 系统代理失败: {exc}")

    logger.info("未检测到代理配置，将直连访问")
    return None


class BrowserManager:
    KEEPALIVE_INTERVAL = int(os.getenv("KEEPALIVE_INTERVAL", "1800"))

    def __init__(self):
        self.browser: Optional[Browser] = None
        self.context: Optional[BrowserContext] = None
        self.page: Optional[Page] = None
        self.playwright = None
        self._lock = asyncio.Lock()
        self._initialized = False
        self._keepalive_task: Optional[asyncio.Task] = None
        self._background_load_task: Optional[asyncio.Task] = None
        self._state_lock = asyncio.Lock()
        self._last_login_status: Dict[str, Any] = {
            "logged_in": False,
            "reason": "uninitialized",
        }

    @property
    def user_data_dir(self) -> Path:
        return Path(os.path.abspath(config.USER_DATA_DIR))

    @property
    def storage_state_path(self) -> Path:
        value = Path(config.STORAGE_STATE_FILE)
        if not value.is_absolute():
            value = Path.cwd() / value
        return value

    async def initialize(self):
        async with self._lock:
            if self._initialized:
                return
            try:
                self.playwright = await async_playwright().start()
                self.user_data_dir.mkdir(parents=True, exist_ok=True)
                proxy_url = _detect_system_proxy()
                proxy_config = {"server": proxy_url} if proxy_url else None
                if proxy_config:
                    logger.info(f"浏览器将使用代理: {proxy_url}")

                self.context = await self.playwright.chromium.launch_persistent_context(
                    user_data_dir=str(self.user_data_dir),
                    headless=config.BROWSER_HEADLESS,
                    proxy=proxy_config,
                    args=[
                        "--no-sandbox",
                        "--disable-blink-features=AutomationControlled",
                        "--disable-dev-shm-usage",
                        f"--window-size={config.BROWSER_WIDTH},{config.BROWSER_HEIGHT}",
                    ],
                    viewport={"width": config.BROWSER_WIDTH, "height": config.BROWSER_HEIGHT},
                    user_agent=(
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
                    ),
                )
                try:
                    self.browser = self.context.browser
                except Exception:
                    self.browser = None

                self.page = self.context.pages[0] if self.context.pages else await self.context.new_page()
                await self.restore_storage_state_if_needed()
                self._initialized = True
                logger.info("浏览器初始化成功（持久化用户数据目录：%s）", self.user_data_dir)
                self._background_load_task = asyncio.create_task(self._background_load_page())
                self._keepalive_task = asyncio.create_task(self._keepalive_loop())
            except Exception as exc:
                logger.error(f"浏览器初始化失败: {exc}")
                await self._do_cleanup()
                raise

    async def restore_storage_state_if_needed(self):
        if not self.context:
            return
        state_path = self.storage_state_path
        if not state_path.exists():
            logger.info("未找到登录态快照文件: %s", state_path)
            return
        cookies_path = self.user_data_dir / "Default" / "Cookies"
        cookies_size = cookies_path.stat().st_size if cookies_path.exists() else -1
        if cookies_size > 0:
            logger.info("Cookies 数据库存在且非空，跳过快照恢复")
            return
        try:
            data = json.loads(state_path.read_text(encoding="utf-8"))
            cookies = data.get("cookies") or []
            if cookies:
                await self.context.add_cookies(cookies)
                logger.info("已从快照恢复 %d 条 cookies", len(cookies))
            else:
                logger.warning("登录态快照存在，但未包含 cookies")
        except Exception as exc:
            logger.warning(f"恢复登录态快照失败: {exc}")

    async def persist_storage_state(self, reason: str = "manual") -> bool:
        if not self.context:
            return False
        async with self._state_lock:
            try:
                state_path = self.storage_state_path
                state_path.parent.mkdir(parents=True, exist_ok=True)
                await self.context.storage_state(path=str(state_path))
                logger.info("已导出登录态快照: %s (reason=%s)", state_path, reason)
                return True
            except Exception as exc:
                logger.warning(f"导出登录态快照失败 ({reason}): {exc}")
                return False

    async def _background_load_page(self):
        try:
            await self.load_initial_page()
        except Exception as exc:
            logger.warning(f"后台预加载失败: {exc}，将在首个任务时重试")
        finally:
            self._background_load_task = None

    async def wait_for_background_load(self):
        task = self._background_load_task
        if task and not task.done():
            try:
                await task
            except Exception as exc:
                logger.debug(f"等待后台预加载完成时忽略异常: {exc}")

    async def goto_page(self, url: str, wait_until: str = "domcontentloaded", timeout: int = 60000):
        if not self.page:
            raise RuntimeError("page_unavailable")
        last_exc: Optional[Exception] = None
        for mode in (wait_until, "load"):
            try:
                await self.page.goto(url, wait_until=mode, timeout=timeout)
                return
            except Exception as exc:
                last_exc = exc
                if "ERR_ABORTED" not in str(exc):
                    break
                logger.warning("页面导航被中断，重试模式=%s url=%s", mode, url)
                await asyncio.sleep(1)
        if last_exc:
            raise last_exc

    async def load_initial_page(self):
        try:
            if not self.page:
                return
            await self.goto_page(config.DOUYIN_BASE_URL, wait_until="load", timeout=60000)
            await self.random_delay(2, 4)
            await asyncio.sleep(3)
            await self.persist_storage_state(reason="initial_load")
            await self.get_login_status(force_refresh=True)
        except Exception as exc:
            logger.error(f"预加载页面失败: {exc}")
            logger.warning("预加载失败但服务继续运行")

    async def _keepalive_loop(self):
        logger.info("登录态保活已启动，间隔 %d 秒", self.KEEPALIVE_INTERVAL)
        while True:
            try:
                await asyncio.sleep(self.KEEPALIVE_INTERVAL)
                if not self._initialized or not self.page or self.page.is_closed():
                    continue
                logger.info("[保活] 访问抖音首页刷新登录态...")
                await self.page.goto(config.DOUYIN_BASE_URL, wait_until="domcontentloaded", timeout=30000)
                await self.random_delay(1, 3)
                await self.persist_storage_state(reason="keepalive")
                await self.get_login_status(force_refresh=True)
                logger.info("[保活] 登录态刷新完成")
            except asyncio.CancelledError:
                logger.info("[保活] 定时任务已取消")
                break
            except Exception as exc:
                logger.warning(f"[保活] 刷新登录态失败: {exc}，下次重试")

    async def get_page(self) -> Page:
        if not self._initialized:
            await self.initialize()
        await self.wait_for_background_load()

        if not self.context:
            logger.warning("浏览器上下文不存在，尝试重启浏览器")
            await self.restart_browser()
        elif not self.page or self.page.is_closed():
            logger.warning("页面已关闭，尝试创建新页面")
            try:
                self.page = await self.context.new_page()
                await self.load_initial_page()
            except Exception as exc:
                logger.error(f"创建新页面失败: {exc}")
                await self.restart_browser()

        if await self.is_page_unresponsive():
            logger.warning("页面无响应，尝试刷新")
            await self.refresh_page()
            if await self.is_page_unresponsive():
                logger.warning("页面刷新后仍不可用，尝试重启浏览器")
                await self.restart_browser()
        return self.page

    async def is_page_unresponsive(self) -> bool:
        try:
            if not self.page or self.page.is_closed():
                return True
            await self.page.title()
            return False
        except Exception:
            return True

    async def get_login_status(self, force_refresh: bool = False) -> Dict[str, Any]:
        if not self._initialized:
            await self.initialize()
        if not self.page:
            return {"logged_in": False, "reason": "page_unavailable"}
        if not force_refresh:
            return dict(self._last_login_status)

        try:
            await self.wait_for_background_load()
            await self.goto_page(config.LOGIN_CHECK_URL, wait_until="load", timeout=30000)
            await self.random_delay(1, 2)
            title = await self.page.title()
            content = await self.page.content()
            has_login_button = await self.page.locator('button[data-e2e="login-button"]').count() > 0
            has_user_avatar = await self.page.locator('[data-e2e="user-avatar"], .avatar-component, .user-name').count() > 0
            cookies = await self.context.cookies([config.DOUYIN_BASE_URL]) if self.context else []
            cookie_names = sorted({cookie.get("name", "") for cookie in cookies if cookie.get("name")})
            suspicious = "验证码中间页" in title or 'login_status":0' in content or 'login_status": 0' in content
            logged_in = bool(has_user_avatar or (cookie_names and not suspicious and not has_login_button))
            reason = "logged_in" if logged_in else ("captcha_or_logged_out" if suspicious or has_login_button else "unknown")
            self._last_login_status = {
                "logged_in": logged_in,
                "reason": reason,
                "title": title,
                "cookie_count": len(cookies),
                "cookie_names": cookie_names,
                "storage_state_file": str(self.storage_state_path),
                "checked_at": datetime.now().isoformat(),
            }
            return dict(self._last_login_status)
        except Exception as exc:
            self._last_login_status = {
                "logged_in": False,
                "reason": f"check_failed: {exc}",
                "storage_state_file": str(self.storage_state_path),
                "checked_at": datetime.now().isoformat(),
            }
            return dict(self._last_login_status)

    async def refresh_page(self):
        try:
            if not self.page or self.page.is_closed():
                await self.restart_browser()
                return
            await self.page.reload(wait_until="load", timeout=60000)
            await self.random_delay()
            await self.persist_storage_state(reason="refresh")
            logger.info("页面刷新成功")
        except Exception as exc:
            logger.error(f"页面刷新失败: {exc}")
            await self.restart_browser()

    async def restart_browser(self):
        logger.info("重启浏览器...")
        await self.cleanup()
        await self.initialize()
        logger.info("浏览器重启完成")

    async def random_delay(self, min_delay: Optional[float] = None, max_delay: Optional[float] = None):
        min_d = min_delay or config.MIN_DELAY
        max_d = max_delay or config.MAX_DELAY
        await asyncio.sleep(random.uniform(min_d, max_d))

    async def take_screenshot(self) -> bytes:
        page = await self.get_page()
        return await page.screenshot()

    async def cleanup(self):
        try:
            if not self._lock.locked():
                async with self._lock:
                    await self._do_cleanup()
            else:
                await self._do_cleanup()
        except Exception as exc:
            logger.error(f"清理资源时出错: {exc}")

    async def _do_cleanup(self):
        try:
            await self.persist_storage_state(reason="cleanup")
            if self._keepalive_task and not self._keepalive_task.done():
                self._keepalive_task.cancel()
                try:
                    await self._keepalive_task
                except asyncio.CancelledError:
                    pass
                self._keepalive_task = None
            if self._background_load_task and not self._background_load_task.done():
                self._background_load_task.cancel()
                try:
                    await self._background_load_task
                except asyncio.CancelledError:
                    pass
                self._background_load_task = None
            if self.page and not self.page.is_closed():
                await self.page.close()
            if self.context:
                await self.context.close()
            if self.playwright:
                await self.playwright.stop()
            self.page = None
            self.context = None
            self.browser = None
            self.playwright = None
            self._initialized = False
            logger.info("浏览器资源清理完成")
        except Exception as exc:
            logger.error(f"执行清理时出错: {exc}")

    async def __aenter__(self):
        await self.initialize()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.cleanup()


browser_manager = BrowserManager()
