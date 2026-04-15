#!/usr/bin/env python3
"""抖音关键词搜索服务启动入口"""
import os
import sys

# 确保工作目录为脚本所在目录（Skill 根目录）
os.chdir(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import uvicorn
from app.core.config import config

if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host=config.API_HOST,
        port=config.API_PORT,
        reload=False,
        log_level="info"
    )
