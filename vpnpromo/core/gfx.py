"""Низкоуровневые графические примитивы: цвета, градиенты, маски, тени.

Общая база для :mod:`core.icons`, :mod:`core.banner`, :mod:`core.watermark`
и :mod:`core.qr`. Всё рисование ведётся в супер-сэмплинге, поэтому большинство
функций принимают размеры уже умноженными на коэффициент.
"""

from __future__ import annotations

import math
from typing import Sequence

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

RGB = tuple[int, int, int]
RGBA = tuple[int, int, int, int]


# --------------------------------------------------------------------------- #
#  Цвета
# --------------------------------------------------------------------------- #


def hex_to_rgb(value: str, default: RGB = (255, 255, 255)) -> RGB:
    """Преобразует ``#RRGGBB`` / ``#RGB`` в кортеж RGB."""
    s = (value or "").strip().lstrip("#")
    try:
        if len(s) == 3:
            return (int(s[0] * 2, 16), int(s[1] * 2, 16), int(s[2] * 2, 16))
        if len(s) == 6:
            return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
        if len(s) == 8:
            return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    except ValueError:
        pass
    return default


def rgb_to_hex(c: Sequence[int]) -> str:
    """Преобразует кортеж RGB в строку ``#RRGGBB``."""
    r, g, b = (max(0, min(255, int(x))) for x in c[:3])
    return f"#{r:02X}{g:02X}{b:02X}"


def lerp_color(a: RGB, b: RGB, t: float) -> RGB:
    """Линейная интерполяция между двумя цветами."""
    t = max(0.0, min(1.0, t))
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))  # type: ignore[return-value]


def relative_luminance(c: RGB) -> float:
    """Относительная яркость цвета по WCAG (0..1)."""
    def ch(v: float) -> float:
        v /= 255.0
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4

    r, g, b = (ch(x) for x in c)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(a: RGB, b: RGB) -> float:
    """Коэффициент контраста между цветами по WCAG (1..21)."""
    la, lb = relative_luminance(a), relative_luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def mix_over(fg: RGB, bg: RGB, alpha: float) -> RGB:
    """Цвет, который получится при наложении ``fg`` с альфой на ``bg``."""
    return lerp_color(bg, fg, alpha)


def ensure_contrast(fg: RGB, bg: RGB, min_ratio: float = 3.0) -> RGB:
    """Минимально сдвигает ``fg``, пока контраст с ``bg`` не достигнет порога.

    Направление сдвига сохраняется: светлый цвет осветляется, тёмный —
    затемняется. Так замысел палитры не переворачивается. Если в выбранном
    направлении порог недостижим, возвращается предельный вариант.
    """
    if contrast_ratio(fg, bg) >= min_ratio:
        return fg
    lighter = relative_luminance(fg) >= relative_luminance(bg)
    target: RGB = (255, 255, 255) if lighter else (14, 16, 22)
    best, best_ratio = fg, contrast_ratio(fg, bg)
    for i in range(1, 21):
        c = lerp_color(fg, target, i / 20.0)
        r = contrast_ratio(c, bg)
        if r >= min_ratio:
            return c
        if r > best_ratio:
            best, best_ratio = c, r
    return best


# --------------------------------------------------------------------------- #
#  Градиенты
# --------------------------------------------------------------------------- #


def linear_gradient(size: tuple[int, int], c1: RGB, c2: RGB, angle_deg: float = 20.0) -> Image.Image:
    """Линейный градиент под углом.

    Args:
        size: (ширина, высота) в пикселях.
        c1: цвет в начале, ``c2`` — в конце.
        angle_deg: угол в градусах, 0 — слева направо, 90 — сверху вниз.
    """
    w, h = max(1, size[0]), max(1, size[1])
    ang = math.radians(angle_deg)
    dx, dy = math.cos(ang), math.sin(ang)

    xs = np.linspace(0.0, 1.0, w, dtype=np.float32)[None, :]
    ys = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
    proj = xs * dx + ys * dy
    lo, hi = float(proj.min()), float(proj.max())
    t = (proj - lo) / (hi - lo) if hi > lo else np.zeros_like(proj)

    a = np.array(c1, dtype=np.float32).reshape(1, 1, 3)
    b = np.array(c2, dtype=np.float32).reshape(1, 1, 3)
    arr = a + (b - a) * t[..., None]
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB")


def radial_gradient(size: tuple[int, int], c1: RGB, c2: RGB, center: tuple[float, float] = (0.35, 0.3)) -> Image.Image:
    """Радиальный градиент от ``c1`` в центре к ``c2`` по краям."""
    w, h = max(1, size[0]), max(1, size[1])
    cx, cy = center
    xs = (np.linspace(0.0, 1.0, w, dtype=np.float32)[None, :] - cx)
    ys = (np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None] - cy)
    d = np.sqrt(xs ** 2 + ys ** 2)
    t = np.clip(d / max(1e-5, float(d.max())), 0.0, 1.0)
    a = np.array(c1, dtype=np.float32).reshape(1, 1, 3)
    b = np.array(c2, dtype=np.float32).reshape(1, 1, 3)
    arr = a + (b - a) * t[..., None]
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB")


# --------------------------------------------------------------------------- #
#  Маски и формы
# --------------------------------------------------------------------------- #


def rounded_rect_mask(size: tuple[int, int], radius: int, ss: int = 1) -> Image.Image:
    """Маска (режим ``L``) скруглённого прямоугольника.

    Args:
        size: итоговый размер маски.
        radius: радиус скругления в пикселях итогового размера.
        ss: коэффициент супер-сэмплинга для гладких краёв.
    """
    w, h = max(1, size[0]), max(1, size[1])
    W, H = w * ss, h * ss
    r = max(0, min(int(radius * ss), min(W, H) // 2))
    m = Image.new("L", (W, H), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, W - 1, H - 1), radius=r, fill=255)
    return m.resize((w, h), Image.LANCZOS) if ss > 1 else m


def circle_mask(diameter: int, ss: int = 4) -> Image.Image:
    """Маска круга заданного диаметра."""
    d = max(1, diameter)
    D = d * ss
    m = Image.new("L", (D, D), 0)
    ImageDraw.Draw(m).ellipse((0, 0, D - 1, D - 1), fill=255)
    return m.resize((d, d), Image.LANCZOS) if ss > 1 else m


def shadow_from_mask(
    mask: Image.Image,
    blur: float,
    alpha: int = 110,
    color: RGB = (0, 0, 0),
    spread: int = 0,
) -> Image.Image:
    """Строит мягкую тень (RGBA) по форме маски.

    Изображение тени крупнее маски на ``pad`` с каждой стороны, чтобы размытие
    не обрезалось. Возвращаемая картинка выравнивается по маске со смещением
    ``(-pad, -pad)``.
    """
    pad = int(blur * 2.5) + spread + 2
    w, h = mask.size
    canvas = Image.new("L", (w + pad * 2, h + pad * 2), 0)
    canvas.paste(mask, (pad, pad))
    if spread:
        canvas = canvas.filter(ImageFilter.MaxFilter(size=spread * 2 + 1))
    canvas = canvas.filter(ImageFilter.GaussianBlur(radius=blur))
    arr = np.asarray(canvas, dtype=np.float32) * (alpha / 255.0)
    out = Image.new("RGBA", canvas.size, color + (0,))
    out.putalpha(Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "L"))
    return out


def shadow_padding(blur: float, spread: int = 0) -> int:
    """Размер поля, добавленного :func:`shadow_from_mask` со всех сторон."""
    return int(blur * 2.5) + spread + 2


def scale_alpha(img: Image.Image, factor: float) -> Image.Image:
    """Умножает альфа-канал RGBA-изображения на коэффициент."""
    factor = max(0.0, min(1.0, factor))
    if factor >= 0.999:
        return img
    r, g, b, a = img.split()
    arr = np.asarray(a, dtype=np.float32) * factor
    return Image.merge("RGBA", (r, g, b, Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "L")))


def stroke_mask(mask: Image.Image, width: int) -> Image.Image:
    """Возвращает маску контура (обводки) заданной толщины внутрь фигуры."""
    if width <= 0:
        return Image.new("L", mask.size, 0)
    inner = mask.filter(ImageFilter.MinFilter(size=width * 2 + 1))
    return Image.fromarray(
        np.clip(np.asarray(mask, np.int16) - np.asarray(inner, np.int16), 0, 255).astype(np.uint8), "L"
    )


def tint(mask: Image.Image, color: RGB, alpha: float = 1.0) -> Image.Image:
    """Красит маску в сплошной цвет, получая RGBA-слой."""
    layer = Image.new("RGBA", mask.size, color + (0,))
    layer.putalpha(mask if alpha >= 0.999 else Image.fromarray(
        (np.asarray(mask, np.float32) * alpha).clip(0, 255).astype(np.uint8), "L"))
    return layer


def paste_rgba(base: Image.Image, layer: Image.Image, pos: tuple[int, int]) -> None:
    """Накладывает RGBA-слой на RGBA-базу с корректным альфа-блендингом."""
    x, y = int(pos[0]), int(pos[1])
    lw, lh = layer.size
    bw, bh = base.size
    if x >= bw or y >= bh or x + lw <= 0 or y + lh <= 0:
        return
    # обрезаем слой по границам базы
    cx0, cy0 = max(0, -x), max(0, -y)
    cx1, cy1 = min(lw, bw - x), min(lh, bh - y)
    if cx1 <= cx0 or cy1 <= cy0:
        return
    if (cx0, cy0, cx1, cy1) != (0, 0, lw, lh):
        layer = layer.crop((cx0, cy0, cx1, cy1))
        x, y = x + cx0, y + cy0
    region = base.crop((x, y, x + layer.width, y + layer.height))
    base.paste(Image.alpha_composite(region, layer), (x, y))


def additive(base: Image.Image, layer: Image.Image) -> Image.Image:
    """Аддитивно (screen) подмешивает светлый слой в базу — для бликов и свечения.

    Альфа базы сохраняется: подсветка не должна делать прозрачные пиксели видимыми.
    """
    b = np.asarray(base, dtype=np.float32)
    l = np.asarray(layer, dtype=np.float32)
    la = (l[..., 3:4] / 255.0) * (b[..., 3:4] / 255.0)
    rgb = b[..., :3] + l[..., :3] * la
    out = np.concatenate([np.clip(rgb, 0, 255), b[..., 3:4]], axis=-1)
    return Image.fromarray(out.astype(np.uint8), "RGBA")


def bezier(p0: tuple[float, float], p1: tuple[float, float], p2: tuple[float, float], n: int = 16) -> list[tuple[float, float]]:
    """Точки квадратичной кривой Безье."""
    pts = []
    for i in range(n + 1):
        t = i / n
        u = 1 - t
        pts.append((
            u * u * p0[0] + 2 * u * t * p1[0] + t * t * p2[0],
            u * u * p0[1] + 2 * u * t * p1[1] + t * t * p2[1],
        ))
    return pts


def even(value: float) -> int:
    """Ближайшее чётное целое, не меньше 2 (требование h264)."""
    return max(2, int(value) // 2 * 2)
