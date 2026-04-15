from typing import Optional
import logging

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from app.services.browser_manager import browser_manager
from app.services.storage import result_storage
from app.services.task_manager import simple_manager

logger = logging.getLogger(__name__)
router = APIRouter()


class SearchRequest(BaseModel):
    keyword: str
    include_author_profile: bool = False
    include_author_ip_location: bool = False


@router.post("/search")
async def search_keyword(request: SearchRequest):
    try:
        if not request.keyword or not request.keyword.strip():
            raise HTTPException(status_code=400, detail="关键词不能为空")
        request_id = await simple_manager.add_task(
            request.keyword.strip(),
            include_author_profile=request.include_author_profile,
            include_author_ip_location=request.include_author_ip_location,
        )
        return {
            "success": True,
            "message": "任务已添加到队列",
            "request_id": request_id,
            "options": {
                "include_author_profile": request.include_author_profile,
                "include_author_ip_location": request.include_author_ip_location,
            },
        }
    except HTTPException:
        raise
    except Exception as exc:
        logger.error(f"处理搜索请求失败: {exc}")
        raise HTTPException(status_code=500, detail="服务器内部错误")


@router.get("/task/{request_id}")
async def get_task_status(request_id: str):
    try:
        task = await simple_manager.get_task_status(request_id)
        if not task:
            raise HTTPException(status_code=404, detail="任务不存在")
        return task
    except HTTPException:
        raise
    except Exception as exc:
        logger.error(f"获取任务状态失败: {exc}")
        raise HTTPException(status_code=500, detail="服务器内部错误")


@router.get("/queue/status")
async def get_queue_status():
    try:
        return simple_manager.get_queue_status()
    except Exception as exc:
        logger.error(f"获取队列状态失败: {exc}")
        raise HTTPException(status_code=500, detail="服务器内部错误")


@router.post("/queue/pause")
async def pause_queue():
    try:
        return simple_manager.pause()
    except Exception as exc:
        logger.error(f"暂停队列失败: {exc}")
        raise HTTPException(status_code=500, detail="暂停失败")


@router.post("/queue/resume")
async def resume_queue():
    try:
        return simple_manager.resume()
    except Exception as exc:
        logger.error(f"恢复队列失败: {exc}")
        raise HTTPException(status_code=500, detail="恢复失败")


@router.get("/results/search")
async def search_saved_results(
    keyword: Optional[str] = Query(None, description="按任务关键词模糊搜索"),
    limit: int = Query(50, ge=1, le=500, description="返回条数上限"),
):
    try:
        records = await result_storage.search(keyword=keyword, limit=limit)
        return {"count": len(records), "data": records}
    except Exception as exc:
        logger.error(f"查询本地结果失败: {exc}")
        raise HTTPException(status_code=500, detail="查询失败")


@router.get("/results/keywords")
async def list_saved_keywords(
    keyword: Optional[str] = Query(None, description="关键词模糊过滤"),
    limit: int = Query(200, ge=1, le=1000, description="返回条数上限"),
):
    try:
        kws = await result_storage.list_keywords(keyword=keyword, limit=limit)
        return {"count": len(kws), "data": kws}
    except Exception as exc:
        logger.error(f"查询关键词列表失败: {exc}")
        raise HTTPException(status_code=500, detail="查询失败")


@router.get("/login/status")
async def login_status(force: bool = Query(True, description="是否强制刷新检查")):
    try:
        return await browser_manager.get_login_status(force_refresh=force)
    except Exception as exc:
        logger.error(f"获取登录状态失败: {exc}")
        raise HTTPException(status_code=500, detail="获取登录状态失败")


@router.post("/login/snapshot")
async def export_login_snapshot():
    try:
        ok = await browser_manager.persist_storage_state(reason="api_snapshot")
        return {"success": ok}
    except Exception as exc:
        logger.error(f"导出登录态快照失败: {exc}")
        raise HTTPException(status_code=500, detail="导出登录态快照失败")
