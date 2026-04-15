import base64
import asyncio
import logging
import time
import requests
from typing import Optional, Tuple, List, Dict, Union
from playwright.async_api import Page, Frame

from app.core.config import config

logger = logging.getLogger(__name__)


class CaptchaSolver:
    """验证码处理类（可扩展多类型）"""

    def __init__(self):
        self.failed_count = 0

    async def wait_for_captcha_disappear(self, page: Page, timeout_s: float = 180) -> bool:
        """等待用户手动完成验证码（不自动破解），直到验证码 iframe 消失或超时。"""
        end_time = time.monotonic() + timeout_s
        while time.monotonic() < end_time:
            try:
                iframe = await page.query_selector('iframe[src*="verifycenter"]')
                if not iframe:
                    return True
            except Exception:
                return True
            await asyncio.sleep(0.5)
        return False

    async def detect_and_solve_captcha(self, page: Page) -> bool:
        """检测并处理验证码（点击图、旋转滑块）"""
        try:
            # 先检测页面直出的旋转拼图/滑块（有些场景不在 iframe 内）
            whirl_container = await page.query_selector('.verify-image-whirl, .captcha-slider, .captcha_verify_slide--button')
            if whirl_container:
                return await self.solve_whirl_puzzle(page)

            # 再检测 iframe 内的验证码
            captcha_iframe = await page.query_selector('iframe[src*="verifycenter"]')
            if not captcha_iframe:
                logger.info("未检测到验证码")
                return True

            await page.wait_for_selector('iframe[src*="verifycenter"]', timeout=5000)
            iframe = await captcha_iframe.content_frame()
            if not iframe:
                logger.error("无法获取验证码 iframe 状态")
                return False

            # 旋转拼图验证码也可能在 iframe 内（你提供的 body 结构就是这种情况）
            try:
                whirl_in_iframe = iframe.locator('#captcha_verify_image, .verify-image-whirl, .captcha-slider-btn')
                count = await whirl_in_iframe.count()
                if count > 0 and await whirl_in_iframe.first.is_visible():
                    return await self.solve_whirl_puzzle(page, frame=iframe)
            except Exception as e:
                logger.debug(f"检测 iframe 旋转拼图失败: {e}")

            # 点击型验证码
            logger.info("检测到点击型验证码，开始处理...")
            await iframe.locator('#captcha_click_image').wait_for(timeout=10000)

            captcha_img = iframe.locator('#captcha_click_image')
            await captcha_img.wait_for(state='visible')
            captcha_screenshot = await captcha_img.screenshot()

            coordinates = await self.recognize_captcha(captcha_screenshot)
            if not coordinates:
                logger.error("验证码识别失败")
                return await self.handle_captcha_failure(page)

            await self.click_captcha(page, coordinates)
            await self.click_confirm_button(page)

            await asyncio.sleep(2)
            captcha_still_exists = await page.query_selector('iframe[src*="verifycenter"]')
            if captcha_still_exists:
                logger.error("验证码验证失败")
                return await self.handle_captcha_failure(page)
            logger.info("验证码处理成功")
            self.reset_failure_count()
            return True

        except Exception as e:
            logger.error(f"验证码处理异常: {e}")
            return await self.handle_captcha_failure(page)

    async def recognize_captcha(self, image_bytes: bytes) -> Optional[List[Tuple[int, int]]]:
        """点选验证码识别"""
        try:
            base64_image = base64.b64encode(image_bytes).decode('utf-8')
            response = requests.post(
                config.CAPTCHA_API_URL,
                json={
                    "token": config.CAPTCHA_TOKEN,
                    "type": config.CAPTCHA_CLICK_TYPE,
                    "image": base64_image
                },
                timeout=30
            )
            result = response.json()
            logger.debug(f"验证码API响应: {result}")
            if result.get('code') == 10000:
                data = result.get('data', {})
                if data.get('code') == 0:
                    coord_str = data.get('data', '')
                    coordinates = []
                    for coord_pair in coord_str.split('|'):
                        if coord_pair:
                            x, y = coord_pair.split(',')
                            coordinates.append((int(x), int(y)))
                    logger.info(f"验证码识别成功，坐标: {coordinates}")
                    return coordinates
            logger.error(f"验证码识别失败: {result}")
            return None
        except Exception as e:
            logger.error(f"验证码识别异常: {e}")
            return None

    async def click_captcha(self, page: Page, coordinates: List[Tuple[int, int]]):
        """点击验证码坐标"""
        try:
            iframe = page.frame_locator('iframe[src*="verifycenter"]').first
            captcha_img = iframe.locator('#captcha_click_image')
            bbox = await captcha_img.bounding_box()
            if not bbox:
                raise Exception("无法获取验证码图片位置")
            img_x, img_y = bbox['x'], bbox['y']
            for x, y in coordinates:
                abs_x = img_x + x
                abs_y = img_y + y
                logger.debug(f"点击验证码坐标 ({abs_x}, {abs_y})")
                await page.mouse.click(abs_x, abs_y)
                await asyncio.sleep(0.5)
            logger.info(f"完成 {len(coordinates)} 个验证码点击")
        except Exception as e:
            logger.error(f"点击验证码失败: {e}")
            raise

    async def click_confirm_button(self, page: Page):
        """点击确认按钮"""
        try:
            iframe = page.frame_locator('iframe[src*="verifycenter"]').first
            confirm_button = iframe.locator('.vc-captcha-verify-button-text')
            await confirm_button.wait_for(state='visible')
            await confirm_button.click()
            logger.info("点击验证码确认按钮")
        except Exception as e:
            logger.error(f"点击确认按钮失败: {e}")
            raise

    async def handle_captcha_failure(self, page: Page) -> bool:
        """通用失败处理：计数+刷新"""
        self.failed_count += 1
        if self.failed_count >= config.CAPTCHA_MAX_RETRY:
            logger.error(f"验证码处理失败次数超过上限({config.CAPTCHA_MAX_RETRY})")
            return False
        logger.info(f"验证码处理失败，尝试刷新 ({self.failed_count}/{config.CAPTCHA_MAX_RETRY})")
        try:
            iframe = page.frame_locator('iframe[src*="verifycenter"]').first
            refresh_button = iframe.locator('.vc-captcha-refresh--text')
            if await refresh_button.is_visible():
                await refresh_button.click()
                await asyncio.sleep(2)
                return await self.detect_and_solve_captcha(page)
            logger.error("无法找到验证码刷新按钮")
            return False
        except Exception as e:
            logger.error(f"刷新验证码失败: {e}")
            return False

    async def check_login_required(self, page: Page) -> bool:
        """检查是否需要登录"""
        try:
            login_element = await page.query_selector('.mV5mWhEp')
            if login_element:
                login_text = await login_element.inner_text()
                if "登录后" in login_text:
                    return True
            login_buttons = await page.query_selector_all('button[data-e2e="login-button"]')
            if login_buttons:
                return True
            current_url = page.url
            if "login" in current_url.lower() or "passport" in current_url.lower():
                return True
            return False
        except Exception as e:
            logger.debug(f"检查登录状态时出错: {e}")
            return False

    def reset_failure_count(self):
        self.failed_count = 0

    def _encode_image_from_url(self, url: Optional[str]) -> Optional[str]:
        """从图片URL或data URL获取base64，失败返回None（兼容 data: 与 http(s) 链接）"""
        if not url:
            return None
        try:
            if url.startswith("data:"):
                parts = url.split(",", 1)
                return parts[1] if len(parts) > 1 else None
            resp = requests.get(url, timeout=15)
            resp.raise_for_status()
            return base64.b64encode(resp.content).decode('utf-8')
        except Exception as e:
            logger.error(f"下载验证码图片失败: {e}")
            return None

    async def _get_whirl_images_base64(self, ctx: Union[Page, Frame]) -> Optional[Tuple[str, str]]:
        """优先从图片src取base64，失败时退回截图，确保下游API拿到可用图像"""
        try:
            outer_img = ctx.locator('#captcha_verify_image').first
            # 只取 img，避免和遮罩 div 形成多个元素导致 strict 报错
            inner_img = ctx.locator('img.captcha-verify-image-slide, img.whirl-img-inner-base').first

            await outer_img.wait_for(state='visible', timeout=5000)
            await inner_img.wait_for(state='visible', timeout=5000)

            outer_src = await outer_img.get_attribute('src')
            inner_src = await inner_img.get_attribute('src')
            # 记录验证码图片URL，便于排查/复现
            logger.info(f"拼图验证码图片URL outer={outer_src}, inner={inner_src}")
            outer_b64 = self._encode_image_from_url(outer_src)
            inner_b64 = self._encode_image_from_url(inner_src)

            if outer_b64 and inner_b64:
                logger.info("已从验证码图片URL获取base64数据")
                return outer_b64, inner_b64

            logger.debug("无法从URL获取base64，改用截图")
            outer_bytes = await outer_img.screenshot()
            inner_bytes = await inner_img.screenshot()
            return (
                base64.b64encode(outer_bytes).decode('utf-8'),
                base64.b64encode(inner_bytes).decode('utf-8'),
            )
        except Exception as e:
            logger.error(f"提取拼图图片失败: {e}")
            return None

    async def solve_whirl_puzzle(self, page: Page, frame: Optional[Frame] = None) -> bool:
        """处理拖动滑块/旋转拼图验证码（type 90015）"""
        ctx: Union[Page, Frame] = frame or page
        max_retry = 5
        for attempt in range(1, max_retry + 1):
            try:
                logger.info(f"检测到旋转拼图验证码，开始第 {attempt} 次尝试")
                slider_btn = ctx.locator('.captcha-slider-btn')
                refresh_btn = ctx.locator('.vc-captcha-refresh--text')

                await slider_btn.wait_for(state='visible', timeout=5000)
                # 这里会直接拿图片 src 转 base64（减少额外截图耗时），失败则自动降级到截图
                images_b64 = await self._get_whirl_images_base64(ctx)
                if not images_b64:
                    logger.error("无法从拼图图片中获取base64，准备刷新重试")
                    if attempt < max_retry and await refresh_btn.is_visible():
                        await refresh_btn.click()
                        await asyncio.sleep(2)
                        continue
                    return False
                out_b64, inner_b64 = images_b64

                resp = requests.post(
                    config.CAPTCHA_API_URL,
                    json={
                        "token": config.CAPTCHA_TOKEN,
                        "type": config.CAPTCHA_WHIRL_TYPE,
                        "out_ring_image": out_b64,
                        "inner_circle_image": inner_b64
                    },
                    timeout=30
                ).json()
                logger.info("旋转拼图识别类型=%s", config.CAPTCHA_WHIRL_TYPE)
                logger.debug(f"旋转拼图API响应: {resp}")
                if resp.get('code') != 10000 or resp.get('data', {}).get('code') != 0:
                    logger.error(f"拼图识别失败: {resp}")
                    if attempt == max_retry:
                        return False
                    await asyncio.sleep(2)
                    if await refresh_btn.is_visible():
                        await refresh_btn.click()
                    continue

                data = resp['data']['data']
                slide_px = data.get('slide_px', 0)
                rotate_angle = data.get('rotate_angle', 0)
                # 接口偏移是从轨道最左算起，拖动从按钮中点起，需要微调（左移一点）
                offset = (rotate_angle if rotate_angle is not None else slide_px) - 30
                logger.info(f"识别结果 slide_px={slide_px}, rotate_angle={rotate_angle}, 使用横向偏移(rotate_angle-30)={offset}")

                bbox = await slider_btn.bounding_box()
                if not bbox:
                    logger.error("无法获取滑块位置")
                    return False
                start_x = bbox['x'] + bbox['width'] / 2
                start_y = bbox['y'] + bbox['height'] / 2
                target_x = start_x + float(offset)

                await page.mouse.move(start_x, start_y)
                await page.mouse.down()
                steps = 20
                delta = (target_x - start_x) / steps
                for i in range(steps):
                    # 额外日志，便于调试拖动路径
                    logger.debug(f"拖动步骤 {i+1}/{steps}, 当前位置X={start_x + delta * (i + 1):.2f}, 目标X={target_x:.2f}")
                    await page.mouse.move(start_x + delta * (i + 1), start_y, steps=1)
                    await asyncio.sleep(0.01)
                await page.mouse.up()

                await asyncio.sleep(2)
                captcha_still_exists = await page.query_selector('iframe[src*="verifycenter"], .verify-image-whirl, .captcha-slider, .captcha_verify_slide--button')
                if not captcha_still_exists:
                    logger.info("旋转拼图验证码处理成功")
                    self.reset_failure_count()
                    return True
                logger.warning("旋转拼图验证失败，验证码仍在，准备重试")
                if attempt < max_retry and await refresh_btn.is_visible():
                    await refresh_btn.click()
                    await asyncio.sleep(2)
            except Exception as e:
                logger.error(f"处理旋转拼图验证码异常: {e}")
                if attempt < max_retry:
                    await asyncio.sleep(3)
                    continue
                return False
        return False


captcha_solver = CaptchaSolver()
