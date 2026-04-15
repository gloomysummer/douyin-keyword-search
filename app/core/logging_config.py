import logging
from logging.handlers import RotatingFileHandler
import os
from .config import config


def setup_logging():
    os.makedirs(os.path.dirname(config.LOG_FILE) or ".", exist_ok=True)
    handlers = [
        RotatingFileHandler(config.LOG_FILE, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"),
        logging.StreamHandler()
    ]
    logging.basicConfig(
        level=getattr(logging, config.LOG_LEVEL, logging.INFO),
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        handlers=handlers,
    )

