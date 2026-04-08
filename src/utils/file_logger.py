"""
utils/file_logger.py — Rotating file-based logging for API & agent output.

Writes verbose agent data to log files so that API responses stay lean
while full raw data is always inspectable under the `logs/` directory.

Usage:
    from src.utils.file_logger import get_file_logger

    api_logger   = get_file_logger("api",    "logs/api.log")
    agent_logger = get_file_logger("agents", "logs/agents.log")
    api_logger.info("Request received")
"""
from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

_MAX_BYTES = 5 * 1024 * 1024  # 5 MB per file
_BACKUP_COUNT = 3              # keep 3 rotated backups
_LOGGERS: dict[str, logging.Logger] = {}


def get_file_logger(name: str, filename: str) -> logging.Logger:
    """
    Return (or create) a named logger that writes to a rotating file.

    Args:
        name:     Logger name suffix (e.g. ``"api"``, ``"agents"``).
        filename: Relative path from project root (e.g. ``"logs/api.log"``).

    Returns:
        A configured ``logging.Logger`` instance.
    """
    if name in _LOGGERS:
        return _LOGGERS[name]

    log_path = Path(__file__).resolve().parent.parent.parent / filename
    log_path.parent.mkdir(parents=True, exist_ok=True)

    logger = logging.getLogger(f"shopkeep.{name}")
    logger.setLevel(logging.DEBUG)
    logger.propagate = False  # don't echo to Rich console handler

    handler = RotatingFileHandler(
        str(log_path),
        maxBytes=_MAX_BYTES,
        backupCount=_BACKUP_COUNT,
        encoding="utf-8",
    )
    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    handler.setFormatter(formatter)
    logger.addHandler(handler)

    _LOGGERS[name] = logger
    return logger
