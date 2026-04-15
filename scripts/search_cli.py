#!/usr/bin/env python3
"""
抖音关键词搜索 CLI 脚本
用法: python scripts/search_cli.py "理财票" --max-pages 3
"""
import asyncio
import argparse
import json
import logging
import os
import sys

# 确保能导入 app 模块
SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(SKILL_DIR)
sys.path.insert(0, SKILL_DIR)

from app.core.config import config
from app.core.logging_config import setup_logging
from app.services.browser_manager import browser_manager
from app.services.captcha_solver import captcha_solver
from app.services.douyin_scraper import douyin_scraper
from app.services.storage import result_storage

from datetime import datetime


def _force_utf8_stdio():
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if stream and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except Exception:
                pass


def _read_keyword(args) -> str:
    if args.keyword_file:
        with open(args.keyword_file, "r", encoding="utf-8-sig") as f:
            return f.read().strip()
    return (args.keyword or "").strip()


async def search_and_save(
    keyword: str,
    max_pages: int = 3,
    include_author_profile: bool = False,
    include_author_ip_location: bool = False,
) -> dict:
    """执行单次搜索并保存结果"""
    logger = logging.getLogger("search_cli")

    # 覆盖 max_pages 配置
    config.MAX_PAGES = max_pages

    logger.info(f"初始化浏览器...")
    await browser_manager.initialize()

    try:
        logger.info(f"开始搜索关键词: {keyword}")
        results = await douyin_scraper.search_keyword(
            keyword,
            include_author_profile=include_author_profile,
            include_author_ip_location=include_author_ip_location,
        )

        task = {
            "request_id": f"cli_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}",
            "keyword": keyword,
            "status": "completed",
            "created_at": datetime.now().isoformat(),
            "started_at": datetime.now().isoformat(),
            "completed_at": datetime.now().isoformat(),
            "result": {
                "keyword": keyword,
                "count": len(results),
                "data": results
            },
            "error": None
        }

        # 保存到 jsonl
        await result_storage.save_result(task)
        logger.info(f"搜索完成，共采集 {len(results)} 条数据，已保存到 {result_storage.file_path}")

        return task

    except Exception as e:
        logger.error(f"搜索失败: {e}")
        task = {
            "request_id": f"cli_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}",
            "keyword": keyword,
            "status": "failed",
            "error": str(e),
            "created_at": datetime.now().isoformat(),
            "completed_at": datetime.now().isoformat(),
            "result": {}
        }
        await result_storage.save_result(task)
        return task

    finally:
        await browser_manager.cleanup()


def main():
    parser = argparse.ArgumentParser(description="抖音关键词搜索 CLI")
    parser.add_argument("keyword", nargs="?", help="搜索关键词")
    parser.add_argument("--keyword-file", help="从 UTF-8 文本文件读取关键词")
    parser.add_argument("--max-pages", type=int, default=3, help="最大采集页数（默认 3）")
    parser.add_argument("--include-author-profile", action="store_true", help="补抓作者主页信息（粉丝、简介手机号优先、否则拼接置顶封面识别）")
    parser.add_argument("--include-author-ip-location", action="store_true", help="保留作者 IP 属地字段")
    parser.add_argument("--output", "-o", help="输出结果到指定 JSON 文件")
    parser.add_argument("--quiet", "-q", action="store_true", help="安静模式，仅输出 JSON 结果")

    args = parser.parse_args()
    _force_utf8_stdio()
    keyword = _read_keyword(args)
    if not keyword:
        parser.error("必须提供 keyword 或 --keyword-file")

    if not args.quiet:
        setup_logging()
    else:
        logging.basicConfig(level=logging.WARNING)

    result = asyncio.run(
        search_and_save(
            keyword,
            args.max_pages,
            include_author_profile=args.include_author_profile,
            include_author_ip_location=args.include_author_ip_location,
        )
    )

    # 输出结果
    output_json = json.dumps(result, ensure_ascii=False, indent=2)

    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(output_json)
        if not args.quiet:
            print(f"\n结果已保存到: {args.output}")
    else:
        print(output_json)


if __name__ == "__main__":
    main()
