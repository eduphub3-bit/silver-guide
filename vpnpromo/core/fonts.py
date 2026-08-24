"""Работа со шрифтами: загрузка, вариативные оси, автоподбор кегля.

Все шрифты лежат в ``assets/fonts``. Используются вариативные TTF, поэтому
насыщенность задаётся числом (ось ``wght``), а не отдельным файлом.
"""

from __future__ import annotations

import functools
import logging
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .config import resource_path

LOG = logging.getLogger(__name__)

#: Шрифт последней надежды — покрывает кириллицу и большинство символов.
FALLBACK = "DejaVuSans.ttf"

#: Моноширинный шрифт для промокода.
MONO = "JetBrainsMono.ttf"


def fonts_dir() -> Path:
    """Каталог со шрифтами."""
    return resource_path("assets", "fonts")


@functools.lru_cache(maxsize=1)
def available_fonts() -> tuple[str, ...]:
    """Имена доступных TTF-файлов (отсортированные)."""
    d = fonts_dir()
    if not d.is_dir():
        LOG.error("Каталог шрифтов не найден: %s", d)
        return ()
    return tuple(sorted(p.name for p in d.glob("*.ttf")))


def font_path(name: str) -> Path:
    """Путь к файлу шрифта по имени; при отсутствии — фолбэк."""
    p = fonts_dir() / name
    if p.is_file():
        return p
    alt = fonts_dir() / FALLBACK
    if name and not p.is_file():
        LOG.debug("Шрифт %s не найден, используется %s", name, FALLBACK)
    if alt.is_file():
        return alt
    fonts = available_fonts()
    if fonts:
        return fonts_dir() / fonts[0]
    raise FileNotFoundError("В assets/fonts нет ни одного TTF")


@functools.lru_cache(maxsize=512)
def load(name: str, size: int, weight: int = 700) -> ImageFont.FreeTypeFont:
    """Загружает шрифт заданного кегля и насыщенности.

    Args:
        name: имя файла из ``assets/fonts``.
        size: кегль в пикселях.
        weight: насыщенность 100–900 (для вариативных шрифтов).
    """
    size = max(1, int(size))
    f = ImageFont.truetype(str(font_path(name)), size)
    _apply_weight(f, weight)
    return f


def _apply_weight(font: ImageFont.FreeTypeFont, weight: int) -> None:
    """Выставляет ось ``wght``, если шрифт вариативный."""
    try:
        axes = font.get_variation_axes()
    except OSError:
        return  # обычный статический шрифт
    if not axes:
        return
    values: list[float] = []
    for ax in axes:
        raw = ax.get("name", b"")
        nm = raw.decode("utf-8", "ignore").lower() if isinstance(raw, bytes) else str(raw).lower()
        lo, hi = float(ax.get("minimum", 0)), float(ax.get("maximum", 0))
        if "weight" in nm:
            values.append(max(lo, min(hi, float(weight))))
        elif "optical" in nm:
            values.append(max(lo, min(hi, float(font.size))))
        else:
            values.append(float(ax.get("default", lo)))
    try:
        font.set_variation_by_axes(values)
    except (OSError, ValueError) as exc:
        LOG.debug("Не удалось выставить оси шрифта: %s", exc)


#: Общий Draw-объект для измерений (не рисует, только считает метрики).
_MEASURE = ImageDraw.Draw(Image.new("L", (1, 1)))


def text_size(text: str, font: ImageFont.FreeTypeFont) -> tuple[int, int]:
    """Ширина и высота нарисованного текста в пикселях."""
    if not text:
        return (0, 0)
    l, t, r, b = _MEASURE.textbbox((0, 0), text, font=font)
    return (int(r - l), int(b - t))


def text_width(text: str, font: ImageFont.FreeTypeFont) -> int:
    """Ширина строки в пикселях."""
    return text_size(text, font)[0]


def line_metrics(font: ImageFont.FreeTypeFont) -> tuple[int, int]:
    """Подъём и спуск шрифта (ascent, descent)."""
    a, d = font.getmetrics()
    return int(a), int(d)


def fit(
    text: str,
    name: str,
    max_width: int,
    size: int,
    weight: int = 700,
    min_size: int | None = None,
    ellipsis: bool = True,
) -> tuple[ImageFont.FreeTypeFont, str]:
    """Подбирает кегль так, чтобы текст влез в ``max_width``.

    Сначала кегль уменьшается (но не ниже ``min_size``), затем строка
    сокращается с многоточием.

    Returns:
        Кортеж (шрифт, возможно укороченный текст).
    """
    min_size = min_size if min_size is not None else max(8, int(size * 0.62))
    cur = max(1, int(size))
    font = load(name, cur, weight)
    if not text:
        return font, text
    while text_width(text, font) > max_width and cur > min_size:
        # шаг пропорционален превышению — сходится за 2–3 итерации
        over = text_width(text, font) / max(1, max_width)
        nxt = max(min_size, int(cur / max(1.02, over ** 0.9)))
        if nxt >= cur:
            nxt = cur - 1
        cur = nxt
        font = load(name, cur, weight)
    if not ellipsis or text_width(text, font) <= max_width:
        return font, text
    return font, truncate(text, font, max_width)


def truncate(text: str, font: ImageFont.FreeTypeFont, max_width: int) -> str:
    """Обрезает строку с многоточием под заданную ширину."""
    if text_width(text, font) <= max_width:
        return text
    ell = "…"
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if text_width(text[:mid].rstrip() + ell, font) <= max_width:
            lo = mid
        else:
            hi = mid - 1
    return (text[:lo].rstrip() + ell) if lo else ell


def wrap(text: str, font: ImageFont.FreeTypeFont, max_width: int, max_lines: int = 2) -> list[str]:
    """Разбивает текст по словам на строки заданной ширины."""
    words = text.split()
    if not words:
        return [""]
    lines: list[str] = []
    cur = words[0]
    for w in words[1:]:
        probe_line = f"{cur} {w}"
        if text_width(probe_line, font) <= max_width:
            cur = probe_line
        else:
            lines.append(cur)
            cur = w
            if len(lines) == max_lines:
                break
    if len(lines) < max_lines:
        lines.append(cur)
    if len(lines) == max_lines:
        lines[-1] = truncate(lines[-1], font, max_width)
    return lines
