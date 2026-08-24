"""Постоянный вотермарк: генерация PNG и план его положения во времени."""

from __future__ import annotations

import logging
import random
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from . import fonts, gfx, icons
from .config import CORNERS, WatermarkConfig
from .templates import substitute

LOG = logging.getLogger(__name__)

#: Супер-сэмплинг при отрисовке вотермарка.
SS = 3


@dataclass
class Segment:
    """Отрезок времени, в котором вотермарк стоит в одной точке."""

    start: float
    end: float
    x: int
    y: int
    corner: str


@dataclass
class WatermarkPlan:
    """Готовый вотермарк и расписание его положений."""

    image: Image.Image
    segments: list[Segment] = field(default_factory=list)
    fade_in: float = 0.0
    fade: float = 0.4
    opacity: float = 0.45

    @property
    def width(self) -> int:
        """Ширина картинки вотермарка."""
        return self.image.width

    @property
    def height(self) -> int:
        """Высота картинки вотермарка."""
        return self.image.height

    @property
    def roaming(self) -> bool:
        """True, если вотермарк переезжает по углам."""
        return len(self.segments) > 1


def render_image(
    cfg: WatermarkConfig,
    video_w: int,
    video_h: int,
    ctx: dict[str, str],
    opacity: float | None = None,
) -> Image.Image | None:
    """Рисует PNG вотермарка с альфа-каналом.

    Args:
        cfg: настройки вотермарка.
        video_w, video_h: размеры кадра — от них считаются пропорции.
        ctx: подстановки для плейсхолдеров в тексте.
        opacity: итоговая прозрачность (если ``None`` — берётся из ``cfg``).

    Returns:
        RGBA-изображение либо ``None``, если рисовать нечего.
    """
    alpha = cfg.opacity if opacity is None else opacity
    alpha = max(0.02, min(1.0, alpha))

    if cfg.mode == "image":
        img = _load_user_image(cfg.image_path, video_h, cfg.size_pct)
        if img is None:
            LOG.warning("Картинка вотермарка недоступна: %s", cfg.image_path)
            return None
        return gfx.scale_alpha(img, alpha)

    text = substitute(cfg.text, ctx).strip()
    if not text:
        return None

    size = max(10, int(video_h * cfg.size_pct))
    S = size * SS
    font = fonts.load(cfg.font, S, 700)
    color = gfx.hex_to_rgb(cfg.color)

    icon_size = int(S * 1.18) if cfg.with_icon else 0
    gap = int(S * 0.34) if cfg.with_icon else 0
    tw = fonts.text_width(text, font)
    asc, desc = font.getmetrics()

    W = icon_size + gap + tw + int(S * 0.20)
    H = max(icon_size, asc + desc) + int(S * 0.20)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    mask = Image.new("L", (W, H), 0)

    tx = icon_size + gap + int(S * 0.10)
    base = (H + asc - desc) // 2
    stroke = max(1, int(S * 0.038)) if cfg.shadow else 0
    ImageDraw.Draw(layer).text((tx, base), text, font=font, fill=color + (255,),
                               anchor="ls", stroke_width=stroke,
                               stroke_fill=(0, 0, 0, 190))
    ImageDraw.Draw(mask).text((tx, base), text, font=font, fill=255, anchor="ls",
                              stroke_width=stroke, stroke_fill=255)

    if cfg.with_icon:
        gm = icons.glyph_mask(cfg.icon, icon_size, ss=2)
        pos = (int(S * 0.06), (H - icon_size) // 2)
        layer.alpha_composite(gfx.tint(gm, color, 1.0), pos)
        mask.paste(gm, pos, gm)

    if cfg.shadow:
        # тень гасим слабее, чем сам знак: так вотермарк читается и на светлом
        # кадре, оставаясь ненавязчивым
        sh = mask.filter(ImageFilter.GaussianBlur(radius=S * 0.10))
        shadow = gfx.scale_alpha(gfx.tint(sh, (0, 0, 0), 0.85), alpha ** 0.55)
        out = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        out.alpha_composite(shadow, (0, max(1, int(S * 0.06))))
        out.alpha_composite(gfx.scale_alpha(layer, alpha))
        layer = out
    else:
        layer = gfx.scale_alpha(layer, alpha)

    return layer.resize((max(1, W // SS), max(1, H // SS)), Image.LANCZOS)


def _load_user_image(path: str, video_h: int, size_pct: float) -> Image.Image | None:
    """Загружает пользовательскую картинку вотермарка и масштабирует её."""
    p = Path(path or "")
    if not p.is_file():
        return None
    try:
        img = Image.open(p).convert("RGBA")
    except (OSError, ValueError) as exc:
        LOG.warning("Не удалось открыть %s: %s", p, exc)
        return None
    target_h = max(8, int(video_h * size_pct * 1.7))
    if img.height != target_h:
        w = max(1, int(img.width * target_h / img.height))
        img = img.resize((w, target_h), Image.LANCZOS)
    return img


def corner_xy(corner: str, video_w: int, video_h: int, wm_w: int, wm_h: int,
              margin: int) -> tuple[int, int]:
    """Координаты вотермарка для заданного угла."""
    right = max(0, video_w - wm_w - margin)
    bottom = max(0, video_h - wm_h - margin)
    return {
        "top_left": (margin, margin),
        "top_right": (right, margin),
        "bottom_left": (margin, bottom),
        "bottom_right": (right, bottom),
    }.get(corner, (right, bottom))


#: Максимальное число отрезков «кочующего» вотермарка (ограничивает граф ffmpeg).
MAX_SEGMENTS = 12


def build_plan(
    cfg: WatermarkConfig,
    video_w: int,
    video_h: int,
    duration: float,
    ctx: dict[str, str],
    rng: random.Random,
) -> WatermarkPlan | None:
    """Готовит вотермарк и расписание его положений на всю длительность ролика.

    Args:
        cfg: настройки вотермарка.
        video_w, video_h: размеры кадра.
        duration: длительность ролика в секундах.
        ctx: подстановки для текста.
        rng: генератор случайных чисел, привязанный к seed копии.

    Returns:
        План либо ``None``, если вотермарк выключен или пуст.
    """
    if not cfg.enabled:
        return None

    jitter = cfg.opacity_jitter
    opacity = cfg.opacity + (rng.uniform(-jitter, jitter) if jitter else 0.0)
    opacity = max(0.05, min(1.0, opacity))

    img = render_image(cfg, video_w, video_h, ctx, opacity)
    if img is None:
        return None

    margin = max(2, int(video_h * cfg.margin_pct))
    first = rng.choice(CORNERS) if cfg.corner == "random" else cfg.corner
    if first not in CORNERS:
        first = "bottom_right"

    segments: list[Segment] = []
    if cfg.roam and duration > cfg.roam_interval * 1.5:
        interval = max(2.0, cfg.roam_interval)
        n = min(MAX_SEGMENTS, max(2, int(duration / interval) + 1))
        corner = first
        for i in range(n):
            start = i * interval
            end = min(duration, (i + 1) * interval)
            if end - start < 0.5:
                break
            x, y = corner_xy(corner, video_w, video_h, img.width, img.height, margin)
            segments.append(Segment(start, end, x, y, corner))
            corner = rng.choice([c for c in CORNERS if c != corner])
    else:
        x, y = corner_xy(first, video_w, video_h, img.width, img.height, margin)
        segments.append(Segment(0.0, duration, x, y, first))

    return WatermarkPlan(
        image=img,
        segments=segments,
        fade_in=max(0.0, cfg.fade_in),
        fade=max(0.05, cfg.roam_fade),
        opacity=opacity,
    )
