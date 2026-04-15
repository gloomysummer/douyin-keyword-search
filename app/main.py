import logging
from datetime import datetime
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.responses import JSONResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from app.core.config import config
from app.core.logging_config import setup_logging
from app.services.browser_manager import browser_manager
from app.api.routes import router as api_router
import time
from pathlib import Path


setup_logging()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("启动抖音搜索服务...")
    try:
        await browser_manager.initialize()
        logger.info("浏览器初始化完成")
    except Exception as e:
        logger.error(f"服务启动失败: {e}")
        raise
    yield
    logger.info("关闭抖音搜索服务...")
    try:
        await browser_manager.cleanup()
    except Exception as e:
        logger.error(f"服务关闭时出错: {e}")


app = FastAPI(
    title="抖音关键词搜索API",
    description="基于Playwright的抖音搜索自动化工具",
    version="2.0.0",
    lifespan=lifespan,
)

app.include_router(api_router)

# 静态文件目录：优先使用 skill 目录下的 static
_static_dir = Path(__file__).resolve().parent.parent / "static"
if _static_dir.is_dir():
    app.mount("/static", StaticFiles(directory=str(_static_dir)), name="static")
else:
    app.mount("/static", StaticFiles(directory="static"), name="static")


@app.get("/")
async def root():
    return {
        "name": "抖音关键词搜索API",
        "version": "2.0.0",
        "mode": "队列模式",
        "endpoints": {
            "search": "POST /search",
            "task_status": "GET /task/{request_id}",
            "queue_status": "GET /queue/status",
            "results_search": "GET /results/search",
            "ui": "GET /ui",
            "static_ui": "GET /static/index.html",
            "docs": "GET /docs"
        }
    }


@app.get("/health")
async def health_check():
    try:
        is_browser_ok = browser_manager._initialized
        status_code = 200 if is_browser_ok else 503
        return JSONResponse(
            status_code=status_code,
            content={
                "status": "healthy" if status_code == 200 else "unhealthy",
                "browser": "ok" if is_browser_ok else "error",
                "timestamp": datetime.now().isoformat()
            }
        )
    except Exception as e:
        logger.error(f"健康检查失败: {e}")
        return JSONResponse(
            status_code=503,
            content={
                "status": "unhealthy",
                "error": str(e),
                "timestamp": datetime.now().isoformat()
            }
        )


@app.get("/ui", response_class=HTMLResponse)
async def ui():
    """返回静态 index.html 内容，附带时间戳避免缓存"""
    html_path = Path(__file__).resolve().parent.parent / "static" / "index.html"
    if not html_path.exists():
        html_path = Path("static/index.html")
    content = html_path.read_text(encoding="utf-8")
    return HTMLResponse(content=content, headers={"Cache-Control": "no-cache"})
