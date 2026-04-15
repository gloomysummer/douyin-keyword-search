import os
import sys
import types
import unittest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)


if "requests" not in sys.modules:
    requests_stub = types.ModuleType("requests")

    def _not_used(*args, **kwargs):
        raise RuntimeError("requests stub should not be used in parser tests")

    requests_stub.post = _not_used
    requests_stub.get = _not_used
    sys.modules["requests"] = requests_stub


if "PIL" not in sys.modules:
    pil_module = types.ModuleType("PIL")

    class _FakeImage:
        pass

    image_module = types.ModuleType("PIL.Image")
    image_module.Image = _FakeImage
    enhance_module = types.ModuleType("PIL.ImageEnhance")
    ops_module = types.ModuleType("PIL.ImageOps")

    pil_module.Image = image_module
    pil_module.ImageEnhance = enhance_module
    pil_module.ImageOps = ops_module

    sys.modules["PIL"] = pil_module
    sys.modules["PIL.Image"] = image_module
    sys.modules["PIL.ImageEnhance"] = enhance_module
    sys.modules["PIL.ImageOps"] = ops_module


if "playwright.async_api" not in sys.modules:
    playwright_module = types.ModuleType("playwright")
    async_api_module = types.ModuleType("playwright.async_api")

    class _FakeType:
        pass

    async def _async_playwright():
        raise RuntimeError("playwright stub should not be used in parser tests")

    async_api_module.Page = _FakeType
    async_api_module.Frame = _FakeType
    async_api_module.Browser = _FakeType
    async_api_module.BrowserContext = _FakeType
    async_api_module.async_playwright = _async_playwright

    playwright_module.async_api = async_api_module
    sys.modules["playwright"] = playwright_module
    sys.modules["playwright.async_api"] = async_api_module

from app.services.douyin_scraper import (
    _extract_gender,
    _extract_json_payload,
    _extract_phone_number,
    _is_low_quality_title,
    _pick_phone_from_digit_candidates,
    DouyinScraper,
)


class DouyinScraperHelperTests(unittest.TestCase):
    def test_extract_phone_number_from_joined_digits(self):
        self.assertEqual(_extract_phone_number("0013800138000"), "13800138000")

    def test_extract_gender(self):
        self.assertEqual(_extract_gender("杭州 · 女 · 30岁"), "女")

    def test_parse_author_profile_page(self):
        scraper = DouyinScraper()
        body_text = "\n".join(
            [
                "测试作者",
                "女 30岁",
                "关注 12 粉丝 3.4万 获赞 9.8万",
                "抖音号：test001",
                "IP属地：浙江",
                "女",
                "30岁",
                "浙江·杭州",
                "更多",
                "合作请联系 13800138000",
                "主营商票贴现",
                "作品",
            ]
        )

        result = scraper.parse_author_profile_page(
            body_text,
            fallback_nickname="测试作者",
            profile_url="https://www.douyin.com/user/demo",
        )

        self.assertEqual(result["author_nickname"], "测试作者")
        self.assertEqual(result["author_gender"], "女")
        self.assertEqual(result["author_region"], "浙江")
        self.assertEqual(result["author_followers_count"], "3.4万")
        self.assertEqual(result["author_phone_number"], "13800138000")
        self.assertEqual(result["author_phone_source"], "author_bio")
        self.assertIn("主营商票贴现", result["author_bio"])

    def test_parse_user_search_candidate_skips_self(self):
        scraper = DouyinScraper()
        candidate = scraper.parse_user_search_candidate(
            "我的\n抖音号：883871388\n2获赞15粉丝",
            "https://www.douyin.com/user/self?from_nav=1",
        )
        self.assertIsNone(candidate)

    def test_pick_best_author_candidate_prefers_real_profile(self):
        scraper = DouyinScraper()
        selected = scraper.pick_best_author_candidate(
            "测试作者",
            [
                {
                    "author_nickname": "我的",
                    "author_profile_url": "https://www.douyin.com/user/self?from_nav=1",
                    "author_bio": "35岁",
                },
                {
                    "author_nickname": "测试作者",
                    "author_profile_url": "https://www.douyin.com/user/demo",
                    "author_bio": "承兑贴现",
                    "author_followers_count": "3.4万",
                },
            ],
        )
        self.assertIsNotNone(selected)
        self.assertEqual(selected["author_profile_url"], "https://www.douyin.com/user/demo")

    def test_low_quality_title_filter(self):
        self.assertTrue(_is_low_quality_title("00:08 19"))
        self.assertTrue(_is_low_quality_title("图文 26"))
        self.assertFalse(_is_low_quality_title("承兑汇票贴现 云信贴现 商票贴现"))

    def test_pick_phone_from_digit_candidates(self):
        result = _pick_phone_from_digit_candidates(
            ["abc", "17715531967", "123"],
            "pinned_video_cover_single",
            cover_group="1",
        )
        self.assertEqual(result["author_phone_number"], "17715531967")
        self.assertEqual(result["author_phone_source"], "pinned_video_cover_single")
        self.assertEqual(result["author_pinned_cover_group"], "1")

    def test_extract_json_payload(self):
        payload = _extract_json_payload('```json {"digits":"18360683383","phone_number":"18360683383"} ```')
        self.assertEqual(payload["digits"], "18360683383")
        self.assertEqual(payload["phone_number"], "18360683383")


if __name__ == "__main__":
    unittest.main()
