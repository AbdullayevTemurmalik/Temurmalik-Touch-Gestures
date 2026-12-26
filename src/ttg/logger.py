"""Rotating file logger for Temurmalik Touch Gestures."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from ttg.constants import LOG_PATH, STATE_DIR


def setup_logger(name: str = "ttg", log_path: Path | None = None, level: int = logging.INFO) -> logging.Logger:
    """Configure and return a rotating logger without duplicating handlers."""
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger

    target_path = log_path or LOG_PATH
    logger.setLevel(level)
    logger.propagate = False

    formatter = logging.Formatter(
        fmt="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    try:
        (target_path.parent if log_path else STATE_DIR).mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            target_path,
            maxBytes=1_000_000,
            backupCount=3,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
    except OSError:
        # Never crash the app if the log directory is read-only.
        pass

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)
    logger.addHandler(stream_handler)
    return logger
