import asyncio
import logging
from collections import deque
from datetime import datetime
from typing import Any, Dict, Optional

from app.core.config import config
from app.services.douyin_scraper import douyin_scraper
from app.services.storage import result_storage

logger = logging.getLogger(__name__)


class SimpleTaskManager:
    """简单队列管理器"""

    def __init__(self):
        self.task_queue = deque()
        self.results: Dict[str, Dict[str, Any]] = {}
        self.processing = False
        self.worker_task = None
        self.paused = False

    async def add_task(
        self,
        keyword: str,
        include_author_profile: bool = False,
        include_author_ip_location: bool = False,
    ) -> str:
        request_id = f"req_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}"
        task = {
            "request_id": request_id,
            "keyword": keyword,
            "status": "pending",
            "created_at": datetime.now().isoformat(),
            "include_author_profile": include_author_profile,
            "include_author_ip_location": include_author_ip_location,
        }
        self.task_queue.append(task)
        self.results[request_id] = task
        if not self.worker_task or self.worker_task.done():
            self.worker_task = asyncio.create_task(self._worker())
        logger.info(
            "任务已添加到队列: %s, 关键词: %s, include_author_profile=%s, include_author_ip_location=%s",
            request_id,
            keyword,
            include_author_profile,
            include_author_ip_location,
        )
        return request_id

    async def get_task_status(self, request_id: str) -> Optional[Dict[str, Any]]:
        return self.results.get(request_id)

    async def _worker(self):
        logger.info("任务处理线程已启动")
        while True:
            try:
                if self.processing or not self.task_queue:
                    await asyncio.sleep(1)
                    continue
                if self.paused:
                    await asyncio.sleep(1)
                    continue
                task = self.task_queue.popleft()
                self.processing = True
                task["status"] = "processing"
                task["started_at"] = datetime.now().isoformat()
                self.results[task["request_id"]] = task
                logger.info(f"开始处理任务: {task['request_id']}")
                try:
                    include_author_profile = task.get("include_author_profile", config.AUTHOR_ENRICH_ENABLED)
                    include_author_ip_location = task.get(
                        "include_author_ip_location",
                        config.AUTHOR_ENRICH_WITH_IP_LOCATION,
                    )
                    results = await douyin_scraper.search_keyword(
                        task["keyword"],
                        include_author_profile=include_author_profile,
                        include_author_ip_location=include_author_ip_location,
                    )
                    task["status"] = "completed"
                    task["completed_at"] = datetime.now().isoformat()
                    task["result"] = {
                        "keyword": task["keyword"],
                        "count": len(results),
                        "data": results,
                    }
                    logger.info(f"任务完成: {task['request_id']}, 采集到 {len(results)} 条数据")
                except Exception as e:
                    task["status"] = "failed"
                    task["error"] = str(e)
                    task["completed_at"] = datetime.now().isoformat()
                    logger.error(f"任务失败: {task['request_id']}, 错误: {e}")
                self.results[task["request_id"]] = task
                try:
                    await result_storage.save_result(task)
                except Exception as e:
                    logger.error(f"落盘结果失败: {e}")
                self.processing = False
            except Exception as e:
                logger.error(f"处理线程异常: {e}")
                self.processing = False
                await asyncio.sleep(5)

    def get_queue_status(self) -> Dict[str, Any]:
        return {
            "queue_size": len(self.task_queue),
            "processing": self.processing,
            "total_results": len(self.results),
            "paused": self.paused,
        }

    def pause(self):
        self.paused = True
        return {"paused": True}

    def resume(self):
        self.paused = False
        return {"paused": False}


simple_manager = SimpleTaskManager()
