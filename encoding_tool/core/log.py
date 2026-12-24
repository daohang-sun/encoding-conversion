# -*- coding: utf-8 -*-
"""日志配置：RotatingFileHandler（1 MiB × 3），日志目录按需创建。"""

from __future__ import annotations

import logging
import logging.handlers
from pathlib import Path

from .. import config

LOGGER_NAME = "encoding_tool"
_FORMAT = "%(asctime)s | %(levelname)s | %(name)s | %(message)s"


def get_logger(name: str = LOGGER_NAME) -> logging.Logger:
    if name == LOGGER_NAME or name.startswith(LOGGER_NAME + "."):
        return logging.getLogger(name)
    return logging.getLogger(f"{LOGGER_NAME}.{name}")


def configure_logging(log_dir: str | Path | None = None,
                      level: int = logging.INFO) -> logging.Logger:
    """配置应用日志；返回 encoding_tool logger。可重复调用不会叠加 handler。"""
    target_dir = Path(log_dir) if log_dir is not None else config.get_log_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    log_path = (target_dir / "app.log").resolve()

    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(level)
    logger.propagate = False

    for handler in list(logger.handlers):
        base = getattr(handler, "baseFilename", None)
        if base and Path(base).resolve() == log_path:
            handler.setLevel(level)
            return logger
        if isinstance(handler, logging.handlers.RotatingFileHandler):
            logger.removeHandler(handler)
            try:
                handler.close()
            except Exception:
                pass

    handler = logging.handlers.RotatingFileHandler(
        log_path,
        maxBytes=config.LOG_MAX_BYTES,
        backupCount=config.LOG_BACKUP_COUNT,
        encoding="utf-8",
        delay=False,
    )
    handler.setLevel(level)
    handler.setFormatter(logging.Formatter(_FORMAT))
    logger.addHandler(handler)
    return logger


def get_configured_log_path() -> Path:
    logger = logging.getLogger(LOGGER_NAME)
    for handler in logger.handlers:
        base = getattr(handler, "baseFilename", None)
        if base:
            return Path(base)
    return config.get_log_file_path()


def read_log_tail(max_lines: int = 300, log_path: str | Path | None = None) -> str:
    """读取日志尾部若干行，用于界面日志面板。"""
    path = Path(log_path) if log_path is not None else get_configured_log_path()
    if not path.exists():
        return ""
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()
        return "".join(lines[-max_lines:])
    except OSError:
        return ""


def clear_log(log_path: str | Path | None = None) -> bool:
    """清空当前日志文件（轮转备份保留）。"""
    path = Path(log_path) if log_path is not None else get_configured_log_path()
    if not path.exists():
        return False
    try:
        with path.open("w", encoding="utf-8") as fh:
            fh.truncate(0)
        return True
    except OSError:
        return False
