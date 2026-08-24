"""Живой предпросмотр баннера и вотермарка поверх кадра из видео.

Баннер рисуется в разрешении самого виджета: все размеры в ядре заданы в
процентах от высоты кадра, поэтому уменьшенный предпросмотр выглядит так же,
как итоговое видео.
"""

from __future__ import annotations

import dataclasses
import logging
import random
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QSize, Qt, QThread, QTimer, Signal, Slot
from PySide6.QtGui import QImage, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QLabel, QSizePolicy, QWidget

from .. import gfx
from .. import watermark as wm_mod
from ..banner import Banner
from ..config import AppConfig
from ..probe import VideoInfo
from ..qr import build_url
from ..unique import build_banner_spec, derive
from .worker import FrameWorker

LOG = logging.getLogger(__name__)

#: Частота обновления анимации предпросмотра, кадр/с.
PREVIEW_FPS = 25

#: Пауза между повторами анимации, с.
LOOP_PAUSE = 0.8

#: Эталонное разрешение, пока файл не выбран: предпросмотр показывает, как
#: реклама будет выглядеть на Full HD.
REF_WIDTH, REF_HEIGHT = 1920, 1080


def pil_to_qimage(img: Image.Image) -> QImage:
    """Преобразует изображение Pillow в :class:`QImage`."""
    rgba = img.convert("RGBA")
    data = rgba.tobytes("raw", "RGBA")
    return QImage(data, rgba.width, rgba.height, rgba.width * 4,
                  QImage.Format.Format_RGBA8888).copy()


def qimage_to_pil(img: QImage) -> Image.Image:
    """Преобразует :class:`QImage` в изображение Pillow."""
    conv = img.convertToFormat(QImage.Format.Format_RGBA8888)
    ptr = conv.constBits()
    raw = bytes(ptr)[: conv.height() * conv.bytesPerLine()]
    out = Image.frombuffer("RGBA", (conv.width(), conv.height()), raw,
                           "raw", "RGBA", conv.bytesPerLine(), 1)
    return out.copy()


def placeholder_background(width: int, height: int, seed: int = 0) -> Image.Image:
    """Синтетический фон, когда видео ещё не выбрано."""
    rng = random.Random(seed)
    base = gfx.linear_gradient((width, height), (28, 32, 44), (74, 62, 96), 55).convert("RGBA")
    from PIL import ImageDraw
    d = ImageDraw.Draw(base, "RGBA")
    for _ in range(7):
        r = rng.randint(height // 6, height // 2)
        cx, cy = rng.randint(0, width), rng.randint(0, height)
        col = (rng.randint(40, 150), rng.randint(40, 150), rng.randint(60, 190), 46)
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=col)
    return base


class LivePreview(QWidget):
    """Виджет предпросмотра: анимированный баннер и/или вотермарк на кадре."""

    error = Signal(str)

    def __init__(
        self,
        ffmpeg: str,
        show_banner: bool = True,
        show_watermark: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.show_banner = show_banner
        self.show_watermark = show_watermark

        self._cfg: AppConfig | None = None
        self._src = ""
        self._info: VideoInfo | None = None
        self._bg_full: Image.Image | None = None
        self._bg_scaled: Image.Image | None = None
        self._banner: Banner | None = None
        self._wm: tuple[Image.Image, int, int] | None = None
        self._seed_index = 0
        self._t = 0.0
        self._canvas = (16, 9)
        self._pixmap: QPixmap | None = None
        self._dirty = True

        self.setMinimumHeight(200)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self._thread = QThread(self)
        self._grabber = FrameWorker(ffmpeg)
        self._grabber.moveToThread(self._thread)
        self._grabber.ready.connect(self._on_frame)
        self._grabber.failed.connect(self.error.emit)
        self._thread.start()

        self._timer = QTimer(self)
        self._timer.setInterval(int(1000 / PREVIEW_FPS))
        self._timer.timeout.connect(self._tick)
        self._timer.start()

        app = QApplication.instance()
        if app is not None:
            # поток обязан остановиться до разрушения объектов Qt
            app.aboutToQuit.connect(self.shutdown)

    # ------------------------------------------------------------------ #

    def shutdown(self) -> None:
        """Останавливает таймер и фоновый поток снятия кадров."""
        self._timer.stop()
        if self._thread is not None and self._thread.isRunning():
            self._thread.quit()
            self._thread.wait(3000)

    def closeEvent(self, event) -> None:                       # noqa: N802 — Qt API
        """Останавливает фоновый поток при закрытии."""
        self.shutdown()
        super().closeEvent(event)

    def sizeHint(self) -> QSize:                               # noqa: N802 — Qt API
        """Рекомендуемый размер виджета."""
        return QSize(640, 300)

    # ------------------------------------------------------------------ #

    def set_config(self, cfg: AppConfig) -> None:
        """Принимает актуальные настройки и перестраивает баннер."""
        self._cfg = cfg
        self._rebuild()

    def set_source(self, path: str, info: VideoInfo | None) -> None:
        """Выбирает видео-источник для фонового кадра."""
        self._src = path or ""
        self._info = info
        self._bg_full = None
        if self._src and info is not None:
            self.another_frame()
        else:
            self._rebuild()

    def another_frame(self) -> None:
        """Берёт другой случайный кадр из выбранного видео."""
        if not self._src or self._info is None:
            self._bg_full = None
            self._rebuild()
            return
        dur = max(0.1, self._info.duration)
        at = random.uniform(dur * 0.08, dur * 0.92)
        QTimer.singleShot(0, lambda: self._grabber.grab(self._src, at, 1280))

    def new_seed(self) -> None:
        """Перегенерирует параметры рекламы (следующий seed копии)."""
        self._seed_index = (self._seed_index + 1) % 1000
        self._rebuild()

    @property
    def seed_index(self) -> int:
        """Индекс копии, используемый для предпросмотра."""
        return self._seed_index

    # ------------------------------------------------------------------ #

    @Slot(str, object)
    def _on_frame(self, src: str, img: QImage) -> None:
        """Получен кадр из фонового потока."""
        if src != self._src:
            return
        self._bg_full = qimage_to_pil(img)
        self._rebuild()

    def resizeEvent(self, event) -> None:                      # noqa: N802 — Qt API
        """Пересобирает предпросмотр под новый размер виджета."""
        super().resizeEvent(event)
        self._rebuild()

    # ------------------------------------------------------------------ #

    def _canvas_size(self) -> tuple[int, int]:
        """Размер холста предпросмотра с сохранением пропорций видео."""
        aw = max(80, self.width() - 8)
        ah = max(60, self.height() - 8)
        if self._info is not None and self._info.height:
            aspect = self._info.width / self._info.height
        elif self._bg_full is not None:
            aspect = self._bg_full.width / max(1, self._bg_full.height)
        else:
            aspect = 16 / 9
        w = aw
        h = int(w / aspect)
        if h > ah:
            h = ah
            w = int(h * aspect)
        return max(64, w // 2 * 2), max(36, h // 2 * 2)

    def _rebuild(self) -> None:
        """Пересобирает фон, баннер и вотермарк под текущий размер холста."""
        cw, ch = self._canvas_size()
        self._canvas = (cw, ch)

        if self._bg_full is not None:
            self._bg_scaled = self._bg_full.resize((cw, ch), Image.LANCZOS).convert("RGBA")
        else:
            self._bg_scaled = placeholder_background(cw, ch, self._seed_index)

        cfg = self._cfg
        self._banner = None
        self._wm = None
        if cfg is None:
            self._dirty = True
            return

        info = self._info or VideoInfo(path=self._src or "preview", duration=15.0,
                                       width=REF_WIDTH, height=REF_HEIGHT, fps=30.0,
                                       rotate=0, has_audio=False)
        preview_info = dataclasses.replace(info, width=cw, height=ch)
        ref_height = info.height

        if self.show_banner and cfg.ad.enabled:
            try:
                plan = derive(cfg, info, self._seed_index,
                              Path(self._src).name if self._src else "preview")
                url = (build_url(cfg.brand.link, Path(self._src).stem or "preview",
                                 cfg.ad.qr_utm) if cfg.ad.show_qr else "")
                spec = build_banner_spec(plan, cfg, preview_info, url)
                spec.fps = PREVIEW_FPS
                # предпросмотр меньше настоящего кадра: сообщаем масштаб,
                # чтобы QR и прочие абсолютные ограничения считались верно
                spec.preview_scale = ch / max(1, ref_height)
                self._banner = Banner(spec)
            except (ValueError, OSError, KeyError) as exc:
                LOG.warning("Предпросмотр баннера недоступен: %s", exc)
                self.error.emit(f"Предпросмотр баннера: {exc}")

        if self.show_watermark and cfg.watermark.enabled:
            try:
                rng = random.Random(self._seed_index * 7919 + 13)
                plan = wm_mod.build_plan(cfg.watermark, cw, ch, 30.0,
                                         cfg.brand.placeholders(), rng)
                if plan is not None and plan.segments:
                    seg = plan.segments[0]
                    self._wm = (plan.image, seg.x, seg.y)
            except (ValueError, OSError) as exc:
                LOG.warning("Предпросмотр вотермарка недоступен: %s", exc)

        self._t = 0.0
        self._dirty = True

    # ------------------------------------------------------------------ #

    def _tick(self) -> None:
        """Шаг анимации."""
        if not self.isVisible():
            return
        if self._banner is not None:
            total = self._banner.spec.duration + LOOP_PAUSE
            self._t = (self._t + 1.0 / PREVIEW_FPS) % max(0.2, total)
            self._dirty = True
        if self._dirty:
            self._compose()
            self.update()

    def _compose(self) -> None:
        """Собирает кадр предпросмотра."""
        self._dirty = False
        if self._bg_scaled is None:
            return
        frame = self._bg_scaled.copy()
        if self._wm is not None:
            img, x, y = self._wm
            gfx.paste_rgba(frame, img, (x, y))
        b = self._banner
        if b is not None and self._t <= b.spec.duration:
            gfx.paste_rgba(frame, b.frame(self._t), (b.band_x, b.band_y))
        self._pixmap = QPixmap.fromImage(pil_to_qimage(frame))

    def paintEvent(self, event) -> None:                       # noqa: N802 — Qt API
        """Рисует текущий кадр по центру виджета."""
        painter = QPainter(self)
        painter.fillRect(self.rect(), Qt.GlobalColor.transparent)
        if self._pixmap is None:
            painter.setPen(Qt.GlobalColor.gray)
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter,
                             "Предпросмотр появится после выбора файла")
            return
        x = (self.width() - self._pixmap.width()) // 2
        y = (self.height() - self._pixmap.height()) // 2
        painter.drawPixmap(x, y, self._pixmap)


class StaticPreview(QLabel):
    """Простой предпросмотр статичной картинки (например, вотермарка)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumHeight(90)

    def set_image(self, img: Image.Image | None) -> None:
        """Показывает изображение Pillow."""
        if img is None:
            self.setText("—")
            self.setPixmap(QPixmap())
            return
        self.setText("")
        self.setPixmap(QPixmap.fromImage(pil_to_qimage(img)))
