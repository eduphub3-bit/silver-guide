"""Настройка логирования приложения (файл с ротацией + консоль/GUI)."""

from __future__ import annotations

import logging
import logging.handlers
import sys
from pathlib import Path

from .config import app_dir, user_config_dir

FORMAT = "%(asctime)s %(levelname)-7s %(name)-18s %(message)s"
DATEFMT = "%H:%M:%S"

_configured = False


def log_dir() -> Path:
    """Каталог для файлов лога."""
    d = app_dir() / "logs"
    try:
        d.mkdir(parents=True, exist_ok=True)
        probe = d / ".w"
        probe.write_text("", encoding="utf-8")
        probe.unlink()
        return d
    except OSError:
        d = user_config_dir() / "logs"
        d.mkdir(parents=True, exist_ok=True)
        return d


def setup(level: int = logging.INFO, console: bool = True) -> Path:
    """Настраивает корневой логгер. Повторные вызовы игнорируются.

    Returns:
        Путь к файлу лога.
    """
    global _configured
    path = log_dir() / "app.log"
    if _configured:
        return path

    root = logging.getLogger()
    root.setLevel(logging.DEBUG)

    fh = logging.handlers.RotatingFileHandler(
        path, maxBytes=2_000_000, backupCount=5, encoding="utf-8")
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(logging.Formatter(FORMAT, DATEFMT))
    root.addHandler(fh)

    if console:
        ch = logging.StreamHandler(sys.stderr)
        ch.setLevel(level)
        ch.setFormatter(logging.Formatter(FORMAT, DATEFMT))
        root.addHandler(ch)

    logging.getLogger("PIL").setLevel(logging.WARNING)
    _configured = True
    return path
