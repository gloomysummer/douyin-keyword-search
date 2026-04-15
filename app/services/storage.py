import asyncio
import json
import os
from datetime import datetime
from typing import Any, Dict, List, Optional

from app.core.config import config


class ResultStorage:
    """本地结果持久化与查询"""

    def __init__(self, base_dir: Optional[str] = None, filename: Optional[str] = None):
        base_dir = base_dir or config.RESULTS_DIR
        filename = filename or config.RESULTS_FILE
        self.base_dir = base_dir
        self.file_path = os.path.join(base_dir, filename)
        os.makedirs(self.base_dir, exist_ok=True)

    async def save_result(self, task: Dict[str, Any]) -> None:
        """异步落盘单条任务结果"""

        def _write():
            self._ensure_utf8_sig_file()
            record = {
                "request_id": task.get("request_id"),
                "keyword": task.get("keyword"),
                "status": task.get("status"),
                "created_at": task.get("created_at"),
                "started_at": task.get("started_at"),
                "completed_at": task.get("completed_at"),
                "result": task.get("result", {}),
                "error": task.get("error"),
                "saved_at": datetime.utcnow().isoformat(),
            }
            with open(self.file_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")

        await asyncio.to_thread(_write)

    def _ensure_utf8_sig_file(self) -> None:
        if not os.path.exists(self.file_path):
            with open(self.file_path, "w", encoding="utf-8-sig") as f:
                f.write("")
            return
        with open(self.file_path, "rb") as f:
            prefix = f.read(3)
        if prefix == b"\xef\xbb\xbf":
            return
        with open(self.file_path, "r", encoding="utf-8") as f:
            content = f.read()
        with open(self.file_path, "w", encoding="utf-8-sig") as f:
            f.write(content)

    async def load_all(self) -> List[Dict[str, Any]]:
        """读取所有结果记录"""

        def _load():
            records: List[Dict[str, Any]] = []
            if not os.path.exists(self.file_path):
                return records
            with open(self.file_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        records.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
            return records

        return await asyncio.to_thread(_load)

    async def search(self, keyword: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
        """在本地结果中按关键词模糊搜索，返回友好结构"""
        records = await self.load_all()
        keyword_lower = (keyword or "").lower()

        matched: List[Dict[str, Any]] = []
        for rec in reversed(records):  # 优先最新
            titles = rec.get("result", {}).get("data") or []
            kw = (rec.get("keyword") or "").strip()
            if keyword_lower and keyword_lower not in kw.lower():
                continue
            matched.append({
                "keyword": kw,
                "data": titles  # list of dict {title, nickname, published_at}
            })
            if len(matched) >= limit:
                break
        return matched

    async def list_keywords(self, keyword: Optional[str] = None, limit: int = 200) -> List[str]:
        """列出已采集的关键词，支持模糊过滤，按时间逆序去重"""
        records = await self.load_all()
        keyword_lower = (keyword or "").lower()
        seen = set()
        result: List[str] = []
        for rec in reversed(records):  # 最新在前
            kw = (rec.get("keyword") or "").strip()
            if not kw or kw in seen:
                continue
            if keyword_lower and keyword_lower not in kw.lower():
                continue
            seen.add(kw)
            result.append(kw)
            if len(result) >= limit:
                break
        return result


result_storage = ResultStorage()
