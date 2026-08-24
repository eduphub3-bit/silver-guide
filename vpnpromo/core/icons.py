"""Векторные иконки, флаги и индикатор скорости, нарисованные средствами Pillow.

Внешних файлов иконок нет: все фигуры строятся из нормализованных координат
(0..1) и рисуются в супер-сэмплинге, поэтому одинаково чисты на 720p и 4K.
"""

from __future__ import annotations

import logging
import math
from typing import Callable, Iterable

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from . import gfx

LOG = logging.getLogger(__name__)

#: Список доступных иконок (для выпадающего списка в GUI).
ICON_NAMES = (
    "shield", "shield_check", "lock", "globe", "bolt",
    "speed", "key", "wifi", "eye_off", "plane",
)

#: Анимации иконки.
ICON_ANIMS = ("none", "pulse", "orbit", "spin", "shield_scan", "bolt_flash")


# --------------------------------------------------------------------------- #
#  Помощники рисования в нормализованных координатах
# --------------------------------------------------------------------------- #


class _Pen:
    """Обёртка над ImageDraw с координатами 0..1 и толщиной в долях стороны."""

    def __init__(self, draw: ImageDraw.ImageDraw, side: float) -> None:
        self.d = draw
        self.s = side

    def _p(self, pt: tuple[float, float]) -> tuple[float, float]:
        return (pt[0] * self.s, pt[1] * self.s)

    def _pts(self, pts: Iterable[tuple[float, float]]) -> list[tuple[float, float]]:
        return [self._p(p) for p in pts]

    def _w(self, w: float) -> int:
        return max(1, int(round(w * self.s)))

    def poly(self, pts: Iterable[tuple[float, float]], fill: int = 255) -> None:
        """Заливает многоугольник."""
        self.d.polygon(self._pts(pts), fill=fill)

    def line(self, pts: Iterable[tuple[float, float]], w: float, fill: int = 255) -> None:
        """Рисует ломаную со скруглёнными стыками."""
        self.d.line(self._pts(pts), fill=fill, width=self._w(w), joint="curve")
        r = self._w(w) / 2
        for x, y in self._pts(pts):  # скругляем концы
            self.d.ellipse((x - r, y - r, x + r, y + r), fill=fill)

    def circle(self, c: tuple[float, float], r: float, fill: int | None = 255,
               outline: int | None = None, w: float = 0.0) -> None:
        """Круг или окружность."""
        cx, cy = self._p(c)
        rr = r * self.s
        box = (cx - rr, cy - rr, cx + rr, cy + rr)
        self.d.ellipse(box, fill=fill, outline=outline, width=self._w(w) if w else 0)

    def ellipse(self, c: tuple[float, float], rx: float, ry: float,
                fill: int | None = None, outline: int | None = 255, w: float = 0.06) -> None:
        """Эллипс (для меридианов глобуса)."""
        cx, cy = self._p(c)
        box = (cx - rx * self.s, cy - ry * self.s, cx + rx * self.s, cy + ry * self.s)
        self.d.ellipse(box, fill=fill, outline=outline, width=self._w(w))

    def arc(self, c: tuple[float, float], r: float, a0: float, a1: float,
            w: float, fill: int = 255) -> None:
        """Дуга заданной толщины."""
        cx, cy = self._p(c)
        rr = r * self.s
        self.d.arc((cx - rr, cy - rr, cx + rr, cy + rr), a0, a1, fill=fill, width=self._w(w))

    def rrect(self, box: tuple[float, float, float, float], r: float, fill: int = 255) -> None:
        """Скруглённый прямоугольник."""
        x0, y0 = self._p((box[0], box[1]))
        x1, y1 = self._p((box[2], box[3]))
        self.d.rounded_rectangle((x0, y0, x1, y1), radius=r * self.s, fill=fill)


# --------------------------------------------------------------------------- #
#  Глифы
# --------------------------------------------------------------------------- #


def _shield_outline() -> list[tuple[float, float]]:
    """Контур щита в нормализованных координатах."""
    pts: list[tuple[float, float]] = [(0.50, 0.03), (0.91, 0.19), (0.91, 0.49)]
    pts += gfx.bezier((0.91, 0.49), (0.88, 0.80), (0.50, 0.97), 22)[1:]
    pts += gfx.bezier((0.50, 0.97), (0.12, 0.80), (0.09, 0.49), 22)[1:]
    pts += [(0.09, 0.19)]
    return pts


def _g_shield(p: _Pen) -> None:
    """Щит с замочком внутри."""
    p.poly(_shield_outline())
    p.arc((0.50, 0.455), 0.115, 180, 360, 0.055, fill=0)
    p.rrect((0.355, 0.45, 0.645, 0.70), 0.05, fill=0)
    p.circle((0.50, 0.545), 0.042, fill=255)
    p.line([(0.50, 0.555), (0.50, 0.625)], 0.045, fill=255)


def _g_shield_check(p: _Pen) -> None:
    """Щит с галочкой."""
    p.poly(_shield_outline())
    p.line([(0.30, 0.49), (0.445, 0.635), (0.715, 0.345)], 0.095, fill=0)


def _g_lock(p: _Pen) -> None:
    """Закрытый замок."""
    p.arc((0.50, 0.435), 0.185, 180, 360, 0.085)
    p.rrect((0.19, 0.435, 0.81, 0.93), 0.11)
    p.circle((0.50, 0.615), 0.062, fill=0)
    p.poly([(0.462, 0.615), (0.538, 0.615), (0.556, 0.795), (0.444, 0.795)], fill=0)


def _g_globe(p: _Pen) -> None:
    """Глобус: окружность, 3 меридиана и 2 параллели."""
    p.circle((0.5, 0.5), 0.44, fill=None, outline=255, w=0.065)
    p.line([(0.5, 0.06), (0.5, 0.94)], 0.055)
    p.ellipse((0.5, 0.5), 0.185, 0.44, fill=None, outline=255, w=0.055)
    for dy in (-0.175, 0.175):
        hw = math.sqrt(max(0.0, 0.44 ** 2 - dy ** 2)) - 0.01
        p.line([(0.5 - hw, 0.5 + dy), (0.5 + hw, 0.5 + dy)], 0.05)


def _g_bolt(p: _Pen) -> None:
    """Молния."""
    p.poly([
        (0.62, 0.03), (0.22, 0.56), (0.44, 0.56),
        (0.38, 0.97), (0.79, 0.43), (0.56, 0.43),
    ])


def _g_speed(p: _Pen) -> None:
    """Спидометр."""
    p.arc((0.50, 0.62), 0.40, 168, 372, 0.085)
    for a in (175, 220, 265, 310, 355):
        rad = math.radians(a)
        r0, r1 = 0.28, 0.335
        p.line([
            (0.50 + math.cos(rad) * r0, 0.62 + math.sin(rad) * r0),
            (0.50 + math.cos(rad) * r1, 0.62 + math.sin(rad) * r1),
        ], 0.045)
    rad = math.radians(-52)
    p.line([(0.50, 0.62), (0.50 + math.cos(rad) * 0.36, 0.62 + math.sin(rad) * 0.36)], 0.075)
    p.circle((0.50, 0.62), 0.085)


def _g_key(p: _Pen) -> None:
    """Ключ."""
    p.circle((0.29, 0.50), 0.235, fill=None, outline=255, w=0.095)
    p.line([(0.50, 0.50), (0.94, 0.50)], 0.085)
    p.line([(0.76, 0.50), (0.76, 0.70)], 0.075)
    p.line([(0.90, 0.50), (0.90, 0.66)], 0.075)


def _g_wifi(p: _Pen) -> None:
    """Значок Wi-Fi."""
    for r in (0.30, 0.53, 0.76):
        p.arc((0.50, 0.86), r, 213, 327, 0.095)
    p.circle((0.50, 0.845), 0.075)


def _g_eye_off(p: _Pen) -> None:
    """Перечёркнутый глаз."""
    outline = gfx.bezier((0.05, 0.50), (0.50, 0.09), (0.95, 0.50), 18)
    outline += gfx.bezier((0.95, 0.50), (0.50, 0.91), (0.05, 0.50), 18)[1:]
    p.line(outline, 0.075)
    p.circle((0.50, 0.50), 0.145)
    p.line([(0.13, 0.13), (0.87, 0.87)], 0.175, fill=0)
    p.line([(0.15, 0.15), (0.85, 0.85)], 0.085, fill=255)


def _g_plane(p: _Pen) -> None:
    """Бумажный самолётик (Telegram)."""
    p.poly([
        (0.04, 0.45), (0.96, 0.07), (0.80, 0.93),
        (0.50, 0.70), (0.33, 0.88), (0.35, 0.63),
    ])
    p.line([(0.355, 0.635), (0.93, 0.11)], 0.028, fill=0)


_GLYPHS: dict[str, Callable[[_Pen], None]] = {
    "shield": _g_shield,
    "shield_check": _g_shield_check,
    "lock": _g_lock,
    "globe": _g_globe,
    "bolt": _g_bolt,
    "speed": _g_speed,
    "key": _g_key,
    "wifi": _g_wifi,
    "eye_off": _g_eye_off,
    "plane": _g_plane,
}


def glyph_mask(name: str, size: int, ss: int = 4) -> Image.Image:
    """Маска (``L``) белого глифа на прозрачном фоне.

    Args:
        name: имя иконки из :data:`ICON_NAMES`.
        size: сторона квадратной маски в пикселях.
        ss: коэффициент супер-сэмплинга.
    """
    size = max(4, int(size))
    S = size * ss
    m = Image.new("L", (S, S), 0)
    fn = _GLYPHS.get(name)
    if fn is None:
        LOG.warning("Неизвестная иконка %r, используется shield", name)
        fn = _g_shield
    fn(_Pen(ImageDraw.Draw(m), float(S)))
    return m.resize((size, size), Image.LANCZOS)


# --------------------------------------------------------------------------- #
#  Значок (иконка на круглой градиентной подложке)
# --------------------------------------------------------------------------- #

#: Доля стороны холста, которую занимает круглая подложка.
BADGE_RATIO = 0.86


def render_badge(
    name: str,
    size: int,
    color_from: gfx.RGB,
    color_to: gfx.RGB,
    accent: gfx.RGB = (255, 255, 255),
    t: float = 0.0,
    anim: str = "none",
    ss: int = 2,
    angle: float = 35.0,
    shape: str = "circle",
) -> Image.Image:
    """Рисует иконку на круглой подложке с градиентом.

    Args:
        name: имя иконки.
        size: сторона квадратного холста (подложка занимает 86 %).
        color_from, color_to: цвета градиента подложки.
        accent: цвет свечения при анимации ``pulse``/``orbit``.
        t: время в секундах (для анимаций).
        anim: имя анимации из :data:`ICON_ANIMS`.
        ss: супер-сэмплинг.
        angle: угол градиента подложки.
        shape: форма подложки — ``circle`` или ``square`` (скруглённый квадрат).

    Returns:
        RGBA-изображение размером ``size × size``.
    """
    size = max(8, int(size))
    S = size * ss
    canvas = Image.new("RGBA", (S, S), (0, 0, 0, 0))

    scale = 1.0
    if anim == "pulse":
        scale = 1.0 + 0.06 * math.sin(t * 2 * math.pi / 1.6)
    badge_d = max(4, int(S * BADGE_RATIO * scale))
    off = (S - badge_d) // 2

    # --- свечение вокруг подложки ---
    if anim in ("pulse", "orbit", "bolt_flash"):
        phase = 0.5 + 0.5 * math.sin(t * 2 * math.pi / 1.6)
        glow_d = int(badge_d * 1.16)
        glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        gm = gfx.circle_mask(glow_d, ss=2)
        glow.paste(gfx.tint(gm, accent, 0.55), ((S - glow_d) // 2, (S - glow_d) // 2), gm)
        glow = glow.filter(ImageFilter.GaussianBlur(radius=S * 0.035))
        canvas = Image.alpha_composite(canvas, gfx.scale_alpha(glow, 0.30 + 0.35 * phase))

    # --- подложка с градиентом ---
    grad = gfx.linear_gradient((badge_d, badge_d), color_from, color_to, angle)
    mask = (gfx.rounded_rect_mask((badge_d, badge_d), int(badge_d * 0.28), ss=2)
            if shape == "square" else gfx.circle_mask(badge_d, ss=2))
    badge = grad.convert("RGBA")
    badge.putalpha(mask)

    # блик сверху — объём
    hl = gfx.radial_gradient((badge_d, badge_d), (255, 255, 255), (255, 255, 255), (0.34, 0.22))
    hl_alpha = np.linspace(70, 0, badge_d, dtype=np.float32)[:, None].repeat(badge_d, axis=1)
    hl_l = Image.fromarray(hl_alpha.astype(np.uint8), "L")
    hl_rgba = hl.convert("RGBA")
    hl_rgba.putalpha(Image.fromarray(
        (np.asarray(hl_l, np.float32) * np.asarray(mask, np.float32) / 255.0).astype(np.uint8), "L"))
    badge = Image.alpha_composite(badge, hl_rgba)

    # тонкая светлая обводка по краю
    rim = gfx.stroke_mask(mask, max(1, int(badge_d * 0.012)))
    badge = Image.alpha_composite(badge, gfx.tint(rim, (255, 255, 255), 0.30))

    # --- глиф ---
    g_size = max(4, int(badge_d * 0.52))
    gm = glyph_mask(name, g_size, ss=3)
    if anim == "spin":
        gm = _spin_glyph(name, g_size, t)
    glyph_layer = Image.new("RGBA", (badge_d, badge_d), (0, 0, 0, 0))
    gpos = ((badge_d - g_size) // 2, (badge_d - g_size) // 2)
    glyph_layer.paste(gfx.tint(gm, (255, 255, 255), 1.0), gpos, gm)

    if anim == "shield_scan":
        glyph_layer = gfx.additive(glyph_layer, _scan_band(badge_d, gm, gpos, t))
    badge = Image.alpha_composite(badge, glyph_layer)

    if anim == "bolt_flash":
        flash = _flash_amount(t)
        if flash > 0.01:
            white = gfx.tint(mask, (255, 255, 255), flash * 0.75)
            badge = gfx.additive(badge, white)

    canvas.paste(badge, (off, off), badge)

    if anim == "orbit":
        canvas = _orbit_dot(canvas, S, badge_d, accent, t)

    return canvas.resize((size, size), Image.LANCZOS)


def _spin_glyph(name: str, size: int, t: float) -> Image.Image:
    """Глиф глобуса с «вращением»: меридианы сдвигаются по фазе."""
    S = size * 3
    m = Image.new("L", (S, S), 0)
    pen = _Pen(ImageDraw.Draw(m), float(S))
    if name != "globe":
        return glyph_mask(name, size, ss=3)
    phase = (t / 3.0) % 1.0
    pen.circle((0.5, 0.5), 0.44, fill=None, outline=255, w=0.065)
    for k in range(3):
        u = ((phase + k / 3.0) % 1.0) * 2 - 1.0          # -1..1
        rx = abs(u) * 0.42
        if rx < 0.012:
            pen.line([(0.5, 0.06), (0.5, 0.94)], 0.05)
        else:
            pen.ellipse((0.5, 0.5), rx, 0.44, fill=None, outline=255, w=0.05)
    for dy in (-0.175, 0.175):
        hw = math.sqrt(max(0.0, 0.44 ** 2 - dy ** 2)) - 0.01
        pen.line([(0.5 - hw, 0.5 + dy), (0.5 + hw, 0.5 + dy)], 0.05)
    return m.resize((size, size), Image.LANCZOS)


def _scan_band(badge_d: int, glyph: Image.Image, gpos: tuple[int, int], t: float) -> Image.Image:
    """Световая полоса, проходящая по глифу сверху вниз (эффект сканирования)."""
    period = 2.4
    p = (t % period) / period
    layer = Image.new("RGBA", (badge_d, badge_d), (0, 0, 0, 0))
    if p > 0.62:
        return layer
    u = p / 0.62
    band_h = max(2, int(badge_d * 0.22))
    y = int(-band_h + u * (badge_d + band_h * 2))
    prof = np.sin(np.linspace(0, math.pi, band_h, dtype=np.float32)) ** 2 * 235
    strip = np.zeros((badge_d, badge_d), dtype=np.float32)
    y0, y1 = max(0, y), min(badge_d, y + band_h)
    if y1 > y0:
        strip[y0:y1, :] = prof[y0 - y: y1 - y][:, None]
    gmask = Image.new("L", (badge_d, badge_d), 0)
    gmask.paste(glyph, gpos)
    strip *= np.asarray(gmask, np.float32) / 255.0
    layer = gfx.tint(Image.fromarray(strip.astype(np.uint8), "L"), (255, 255, 255), 1.0)
    return layer.filter(ImageFilter.GaussianBlur(radius=badge_d * 0.012))


def _flash_amount(t: float, period: float = 2.6) -> float:
    """Интенсивность вспышки молнии в момент ``t`` (0..1)."""
    p = t % period
    if p > 0.26:
        return 0.0
    return float(math.sin(math.pi * (p / 0.26)) ** 3)


def _orbit_dot(canvas: Image.Image, S: int, badge_d: int, accent: gfx.RGB, t: float) -> Image.Image:
    """Точка, летящая по орбите вокруг подложки."""
    ang = (t / 2.2) * 2 * math.pi
    r = badge_d / 2 + S * 0.045
    cx, cy = S / 2 + math.cos(ang) * r, S / 2 + math.sin(ang) * r
    d = max(3, int(S * 0.075))
    dot = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    dm = gfx.circle_mask(d, ss=3)
    dot.paste(gfx.tint(dm, accent, 1.0), (int(cx - d / 2), int(cy - d / 2)), dm)
    halo = dot.filter(ImageFilter.GaussianBlur(radius=S * 0.02))
    return Image.alpha_composite(Image.alpha_composite(canvas, gfx.scale_alpha(halo, 0.7)), dot)


# --------------------------------------------------------------------------- #
#  Флаги стран
# --------------------------------------------------------------------------- #

#: Описание флагов: («horizontal»/«vertical», список цветов) либо «special».
_FLAGS: dict[str, tuple[str, list[gfx.RGB]]] = {
    "NL": ("h", [(174, 28, 40), (255, 255, 255), (33, 70, 139)]),
    "DE": ("h", [(0, 0, 0), (221, 0, 0), (255, 206, 0)]),
    "FR": ("v", [(0, 35, 149), (255, 255, 255), (237, 41, 57)]),
    "IT": ("v", [(0, 140, 69), (255, 255, 255), (205, 33, 42)]),
    "RU": ("h", [(255, 255, 255), (0, 57, 166), (213, 43, 30)]),
    "PL": ("h", [(255, 255, 255), (220, 20, 60)]),
    "UA": ("h", [(0, 87, 183), (255, 215, 0)]),
    "ID": ("h", [(255, 0, 0), (255, 255, 255)]),
    "AT": ("h", [(237, 41, 57), (255, 255, 255), (237, 41, 57)]),
    "ES": ("h", [(198, 11, 30), (255, 196, 0), (198, 11, 30)]),
    "SE": ("cross", [(0, 106, 167), (254, 204, 0)]),
    "FI": ("cross", [(255, 255, 255), (0, 53, 128)]),
    "CH": ("swiss", [(213, 43, 30), (255, 255, 255)]),
    "JP": ("disc", [(255, 255, 255), (188, 0, 45)]),
    "TR": ("crescent", [(227, 10, 23), (255, 255, 255)]),
    "SG": ("sg", [(237, 41, 57), (255, 255, 255)]),
    "US": ("us", [(178, 34, 52), (255, 255, 255), (60, 59, 110)]),
    "GB": ("gb", [(1, 33, 105), (255, 255, 255), (200, 16, 46)]),
    "CA": ("ca", [(255, 0, 0), (255, 255, 255)]),
    "KZ": ("disc", [(0, 175, 202), (255, 199, 44)]),
    "AE": ("ae", [(0, 115, 47), (255, 255, 255), (0, 0, 0), (255, 0, 0)]),
    "NO": ("cross", [(186, 12, 47), (255, 255, 255)]),
}


def flag(code: str, width: int, height: int, ss: int = 4, radius_ratio: float = 0.14) -> Image.Image:
    """Рисует прямоугольный флаг страны.

    Args:
        code: двухбуквенный код страны (ISO 3166-1 alpha-2).
        width, height: размер в пикселях.
        ss: супер-сэмплинг.
        radius_ratio: скругление углов в долях высоты.

    Returns:
        RGBA-изображение. Для неизвестного кода — серая плашка с буквами кода.
    """
    width, height = max(2, int(width)), max(2, int(height))
    W, H = width * ss, height * ss
    img = Image.new("RGB", (W, H), (120, 124, 132))
    d = ImageDraw.Draw(img)
    kind, cols = _FLAGS.get(code.upper(), ("unknown", [(120, 124, 132)]))

    if kind == "h":
        n = len(cols)
        for i, c in enumerate(cols):
            d.rectangle((0, H * i / n, W, H * (i + 1) / n), fill=c)
    elif kind == "v":
        n = len(cols)
        for i, c in enumerate(cols):
            d.rectangle((W * i / n, 0, W * (i + 1) / n, H), fill=c)
    elif kind == "cross":
        bg, fg = cols[0], cols[1]
        d.rectangle((0, 0, W, H), fill=bg)
        cw, cx = H * 0.18, W * 0.36
        d.rectangle((0, H / 2 - cw / 2, W, H / 2 + cw / 2), fill=fg)
        d.rectangle((cx - cw / 2, 0, cx + cw / 2, H), fill=fg)
    elif kind == "swiss":
        d.rectangle((0, 0, W, H), fill=cols[0])
        aw, al = H * 0.16, H * 0.52
        d.rectangle((W / 2 - aw / 2, H / 2 - al / 2, W / 2 + aw / 2, H / 2 + al / 2), fill=cols[1])
        d.rectangle((W / 2 - al / 2, H / 2 - aw / 2, W / 2 + al / 2, H / 2 + aw / 2), fill=cols[1])
    elif kind == "disc":
        d.rectangle((0, 0, W, H), fill=cols[0])
        r = H * 0.30
        d.ellipse((W / 2 - r, H / 2 - r, W / 2 + r, H / 2 + r), fill=cols[1])
    elif kind == "crescent":
        d.rectangle((0, 0, W, H), fill=cols[0])
        r = H * 0.29
        cx, cy = W * 0.36, H / 2
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=cols[1])
        r2 = r * 0.80
        d.ellipse((cx + r * 0.26 - r2, cy - r2, cx + r * 0.26 + r2, cy + r2), fill=cols[0])
        _star(d, (W * 0.60, cy), H * 0.15, cols[1])
    elif kind == "sg":
        d.rectangle((0, 0, W, H / 2), fill=cols[0])
        d.rectangle((0, H / 2, W, H), fill=cols[1])
        r = H * 0.19
        cx, cy = W * 0.17, H * 0.25
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=cols[1])
        d.ellipse((cx + r * 0.42 - r, cy - r, cx + r * 0.42 + r, cy + r), fill=cols[0])
    elif kind == "us":
        red, white, blue = cols
        for i in range(13):
            d.rectangle((0, H * i / 13, W, H * (i + 1) / 13), fill=red if i % 2 == 0 else white)
        d.rectangle((0, 0, W * 0.42, H * 7 / 13), fill=blue)
        for row in range(5):
            for col in range(6):
                _star(d, (W * 0.042 + col * W * 0.068, H * 0.05 + row * H * 0.1), H * 0.030, white)
    elif kind == "gb":
        blue, white, red = cols
        d.rectangle((0, 0, W, H), fill=blue)
        d.line((0, 0, W, H), fill=white, width=int(H * 0.22))
        d.line((W, 0, 0, H), fill=white, width=int(H * 0.22))
        d.line((0, 0, W, H), fill=red, width=int(H * 0.10))
        d.line((W, 0, 0, H), fill=red, width=int(H * 0.10))
        d.rectangle((0, H * 0.34, W, H * 0.66), fill=white)
        d.rectangle((W * 0.38, 0, W * 0.62, H), fill=white)
        d.rectangle((0, H * 0.40, W, H * 0.60), fill=red)
        d.rectangle((W * 0.43, 0, W * 0.57, H), fill=red)
    elif kind == "ca":
        red, white = cols
        d.rectangle((0, 0, W, H), fill=white)
        d.rectangle((0, 0, W * 0.25, H), fill=red)
        d.rectangle((W * 0.75, 0, W, H), fill=red)
        _maple(d, (W / 2, H / 2), H * 0.34, red)
    elif kind == "ae":
        green, white, black, red = cols
        d.rectangle((0, 0, W, H / 3), fill=green)
        d.rectangle((0, H / 3, W, H * 2 / 3), fill=white)
        d.rectangle((0, H * 2 / 3, W, H), fill=black)
        d.rectangle((0, 0, W * 0.26, H), fill=red)
    else:
        d.rectangle((0, 0, W, H), fill=(120, 124, 132))

    out = img.convert("RGBA")
    mask = gfx.rounded_rect_mask((W, H), int(H * radius_ratio), ss=1)
    out.putalpha(mask)
    out = out.resize((width, height), Image.LANCZOS)
    # тонкая тёмная рамка, чтобы белые флаги читались на светлом фоне
    border = gfx.stroke_mask(gfx.rounded_rect_mask((width, height), int(height * radius_ratio), ss=3), 1)
    return Image.alpha_composite(out, gfx.tint(border, (0, 0, 0), 0.28))


def _star(d: ImageDraw.ImageDraw, c: tuple[float, float], r: float, fill: gfx.RGB) -> None:
    """Пятиконечная звезда."""
    pts = []
    for i in range(10):
        rad = r if i % 2 == 0 else r * 0.42
        a = -math.pi / 2 + i * math.pi / 5
        pts.append((c[0] + math.cos(a) * rad, c[1] + math.sin(a) * rad))
    d.polygon(pts, fill=fill)


def _maple(d: ImageDraw.ImageDraw, c: tuple[float, float], r: float, fill: gfx.RGB) -> None:
    """Упрощённый кленовый лист."""
    norm = [
        (0.0, -1.0), (0.14, -0.52), (0.42, -0.62), (0.33, -0.28), (0.78, 0.02),
        (0.62, 0.14), (0.70, 0.44), (0.28, 0.36), (0.20, 0.50), (0.09, 1.0),
        (-0.09, 1.0), (-0.20, 0.50), (-0.28, 0.36), (-0.70, 0.44), (-0.62, 0.14),
        (-0.78, 0.02), (-0.33, -0.28), (-0.42, -0.62), (-0.14, -0.52),
    ]
    d.polygon([(c[0] + x * r, c[1] + y * r) for x, y in norm], fill=fill)


# --------------------------------------------------------------------------- #
#  Индикатор скорости
# --------------------------------------------------------------------------- #


def speed_meter(
    width: int,
    height: int,
    progress: float,
    color: gfx.RGB,
    accent: gfx.RGB = (255, 255, 255),
    ss: int = 3,
    backdrop: bool = True,
) -> Image.Image:
    """Мини-график роста скорости: линия «ползёт» вверх слева направо.

    Args:
        width, height: размер виджета.
        progress: 0..1 — насколько линия прорисована.
        color: цвет заливки под линией.
        accent: цвет линии и бегущей точки.
        ss: супер-сэмплинг.
        backdrop: рисовать ли тёмную подложку (нужна на цветной плашке).
    """
    width, height = max(4, int(width)), max(4, int(height))
    W, H = width * ss, height * ss
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    if backdrop:
        bm = gfx.rounded_rect_mask((W, H), int(H * 0.22), ss=1)
        img = Image.alpha_composite(img, gfx.tint(bm, (8, 12, 20), 0.46))
        img = Image.alpha_composite(img, gfx.tint(gfx.stroke_mask(bm, max(1, int(H * 0.014))),
                                                  (255, 255, 255), 0.22))
    d = ImageDraw.Draw(img)
    p = max(0.0, min(1.0, progress))

    n = 48
    pad_x, pad_y = W * 0.15, H * 0.22
    curve = []
    for i in range(n + 1):
        u = i / n
        # плавный рост с лёгкими «ступеньками» — похоже на замер скорости
        y = (u ** 0.62) * 0.82 + math.sin(u * 9.0) * 0.042 * (1 - u * 0.5)
        curve.append((pad_x + u * (W - pad_x * 2), H - pad_y - y * (H - pad_y * 2)))

    # базовая линия
    d.line((pad_x, H - pad_y, W - pad_x, H - pad_y), fill=(255, 255, 255, 80),
           width=max(1, int(H * 0.022)))

    k = max(2, int(len(curve) * p))
    seg = curve[:k]
    if len(seg) >= 2:
        poly = seg + [(seg[-1][0], H - pad_y), (seg[0][0], H - pad_y)]
        fill_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(fill_layer).polygon(poly, fill=accent + (85,))
        img = Image.alpha_composite(img, fill_layer)
        d = ImageDraw.Draw(img)
        # линия всегда белая: на тёмной подложке она читается при любой палитре
        d.line(seg, fill=(255, 255, 255, 255), width=max(2, int(H * 0.075)), joint="curve")
        hx, hy = seg[-1]
        r = H * 0.085
        d.ellipse((hx - r * 2.2, hy - r * 2.2, hx + r * 2.2, hy + r * 2.2),
                  fill=accent + (90,))
        d.ellipse((hx - r, hy - r, hx + r, hy + r), fill=(255, 255, 255, 255))
    return img.resize((width, height), Image.LANCZOS)
