"""Точка входа VPN Promo Studio (GUI)."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

if __package__ in (None, ""):                       # запуск как `python main.py`
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtWidgets import QApplication, QMessageBox

from vpnpromo.core import logs
from vpnpromo.core.config import (
    AppConfig, default_config, default_output_dir, resource_path, settings_path)
from vpnpromo.core.gui import theme
from vpnpromo.core.gui.main_window import MainWindow
from vpnpromo.core.probe import ProbeError, find_binary

LOG = logging.getLogger(__name__)


def load_settings() -> AppConfig:
    """Загружает настройки: автосохранение → ``presets/default.json`` → дефолты."""
    path = settings_path()
    if path.exists():
        cfg = AppConfig.load(path)
    else:
        bundled = resource_path("presets", "default.json")
        if bundled.is_file():
            LOG.info("Первый запуск: настройки взяты из %s", bundled)
            cfg = AppConfig.load(bundled)
        else:
            cfg = default_config()
    if not cfg.output.out_dir.strip():
        cfg.output.out_dir = default_output_dir()
    return cfg


def main() -> int:
    """Запускает графическое приложение."""
    log_path = logs.setup(logging.INFO)
    LOG.info("VPN Promo Studio запускается, лог: %s", log_path)

    app = QApplication(sys.argv)
    app.setApplicationName("VPN Promo Studio")
    app.setOrganizationName("VPN Promo Studio")
    theme.apply(app)

    cfg = load_settings()
    try:
        ffmpeg = find_binary("ffmpeg", cfg.output.ffmpeg_path)
        ffprobe = find_binary("ffprobe", cfg.output.ffprobe_path)
    except ProbeError as exc:
        QMessageBox.critical(None, "ffmpeg не найден",
                             f"{exc}\n\nПриложение запустится, но обработка будет недоступна "
                             f"до указания пути на вкладке «Вывод».")
        ffmpeg = ffprobe = ""

    window = MainWindow(cfg, ffmpeg, ffprobe)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
