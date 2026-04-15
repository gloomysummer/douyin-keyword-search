import os
from urllib.parse import quote

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass


class Config:
    """全局配置（优先读取环境变量，否则使用默认值）"""

    CAPTCHA_API_URL = os.getenv("CAPTCHA_API_URL", "http://api.jfbym.com/api/YmServer/customApi")
    CAPTCHA_TOKEN = os.getenv("CAPTCHA_TOKEN", "ztHuVl5CyAUmysjHM2TPJQcyCyB5qK6s3nMh7EE1Lds")
    CAPTCHA_TYPE = os.getenv("CAPTCHA_TYPE", "30101")
    CAPTCHA_CLICK_TYPE = os.getenv("CAPTCHA_CLICK_TYPE", CAPTCHA_TYPE)
    CAPTCHA_WHIRL_TYPE = os.getenv("CAPTCHA_WHIRL_TYPE", "90004")

    DOUYIN_BASE_URL = "https://www.douyin.com"

    BROWSER_HEADLESS = os.getenv("BROWSER_HEADLESS", "false").lower() in ("true", "1", "yes")
    BROWSER_TIMEOUT = int(os.getenv("BROWSER_TIMEOUT", "30000"))
    BROWSER_WIDTH = int(os.getenv("BROWSER_WIDTH", "1920"))
    BROWSER_HEIGHT = int(os.getenv("BROWSER_HEIGHT", "1080"))

    MIN_DELAY = float(os.getenv("MIN_DELAY", "2"))
    MAX_DELAY = float(os.getenv("MAX_DELAY", "5"))

    MAX_RETRY_COUNT = int(os.getenv("MAX_RETRY_COUNT", "3"))
    CAPTCHA_MAX_RETRY = int(os.getenv("CAPTCHA_MAX_RETRY", "3"))

    MAX_PAGES = int(os.getenv("MAX_PAGES", "3"))
    SCROLL_DELAY = float(os.getenv("SCROLL_DELAY", "2"))

    API_HOST = os.getenv("API_HOST", "0.0.0.0")
    API_PORT = int(os.getenv("API_PORT", "8010"))

    QUEUE_MAX_SIZE = int(os.getenv("QUEUE_MAX_SIZE", "100"))
    PROCESSING_TIMEOUT = int(os.getenv("PROCESSING_TIMEOUT", "300"))

    LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
    LOG_FILE = os.getenv("LOG_FILE", "douyin_search.log")

    RESULTS_DIR = os.getenv("RESULTS_DIR", "data")
    RESULTS_FILE = os.getenv("RESULTS_FILE", "search_results.jsonl")

    USER_DATA_DIR = os.getenv("USER_DATA_DIR", "browser_data")
    STORAGE_STATE_FILE = os.getenv("STORAGE_STATE_FILE", "browser_state.json")
    LOGIN_CHECK_URL = os.getenv("LOGIN_CHECK_URL", "https://www.douyin.com/")

    AUTHOR_ENRICH_ENABLED = os.getenv("AUTHOR_ENRICH_ENABLED", "false").lower() in ("true", "1", "yes")
    AUTHOR_ENRICH_WITH_IP_LOCATION = os.getenv("AUTHOR_ENRICH_WITH_IP_LOCATION", "false").lower() in ("true", "1", "yes")
    AUTHOR_ENRICH_LIMIT = int(os.getenv("AUTHOR_ENRICH_LIMIT", "30"))
    AUTHOR_PHONE_OCR_ENABLED = os.getenv("AUTHOR_PHONE_OCR_ENABLED", "true").lower() in ("true", "1", "yes")
    AUTHOR_PINNED_COVER_LIMIT = int(os.getenv("AUTHOR_PINNED_COVER_LIMIT", "3"))
    DASHSCOPE_API_KEY = os.getenv("DASHSCOPE_API_KEY", "")
    DASHSCOPE_BASE_URL = os.getenv("DASHSCOPE_BASE_URL", "").strip()
    AUTHOR_PHONE_VLM_MODEL = os.getenv("AUTHOR_PHONE_VLM_MODEL", "qwen3.6-plus")
    AUTHOR_PHONE_VLM_TIMEOUT = int(os.getenv("AUTHOR_PHONE_VLM_TIMEOUT", "90"))

    @classmethod
    def get_dashscope_base_url(cls) -> str:
        if cls.DASHSCOPE_BASE_URL:
            return cls.DASHSCOPE_BASE_URL
        if cls.DASHSCOPE_API_KEY.startswith("sk-sp-"):
            return "https://coding.dashscope.aliyuncs.com/v1"
        return "https://dashscope.aliyuncs.com/compatible-mode/v1"

    @classmethod
    def get_search_url(cls, keyword: str) -> str:
        encoded = quote(keyword)
        return f"{cls.DOUYIN_BASE_URL}/search/{encoded}?aid=23c89f79-cef5-48c2-80b0-43a6eb0c1ebb&type=general"


config = Config()
