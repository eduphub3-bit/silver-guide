"""Генерация кадров анимированного рекламного баннера.

Модуль строит «плашку» (горизонтальный бар) либо вертикальную карточку,
раскладывает содержимое в процентах от высоты кадра и отдаёт RGBA-кадры
анимации. Кадры складываются в оверлейную «ленту» шириной во всё видео —
её потом накладывает ffmpeg.

Быстродействие: статичные слои (фон, текст, CTA, флаги, QR) рисуются один раз
в супер-сэмплинге и кэшируются, а покадрово досоставляются только динамические
элементы (иконка, свечение, блик, подчёркивание, пульсация промокода).
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from typing import Iterable, Sequence

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import easing, fonts, gfx, icons, styles
from . import qr as qr_mod

LOG = logging.getLogger(__name__)

#: Анимации появления.
ANIMS_IN = ("slide_up", "slide_side", "pop", "blur_in", "unfold", "typewriter")
#: Анимации ухода.
ANIMS_OUT = ("reverse", "fade_down")

#: Коэффициент супер-сэмплинга статичных слоёв.
SS = 2

#: Доля кегля, приходящаяся на высоту прописных букв (усреднённо для гротесков).
#: Используется для оптического центрирования чипов и флагов по строке.
CAP_RATIO = 0.72


# --------------------------------------------------------------------------- #
#  Описание баннера
# --------------------------------------------------------------------------- #


@dataclass
class BannerSpec:
    """Полностью разрешённые параметры одного показа баннера."""

    video_w: int
    video_h: int

    layout: str = "bar"                 # bar | card
    #: идентификатор стиля блока (см. :mod:`core.styles`)
    style: str = "pill"
    position: str = "bottom"
    height_pct: float = 0.11
    margin_pct: float = 0.04
    margin_x_pct: float = 0.04
    opacity: float = 0.90
    radius_style: str = "pill"          # pill | soft

    headline: str = ""
    #: строка подписи с плейсхолдерами (``{domain} · промокод {promo}``)
    subline: str = ""
    cta: str = ""
    ctx: dict[str, str] = field(default_factory=dict)

    pal: dict[str, str] = field(default_factory=lambda: {
        "from": "#7C3AED", "to": "#06B6D4", "text": "#FFFFFF", "accent": "#A5F3FC",
    })
    font: str = "Inter.ttf"
    mono_font: str = fonts.MONO
    grad_angle: float = 28.0

    icon: str = "shield_check"
    icon_anim: str = "pulse"

    show_cta: bool = True
    show_promo_chip: bool = True
    show_flags: bool = False
    flags: list[str] = field(default_factory=list)
    show_speed: bool = False
    #: ссылка для QR-кода; пусто — QR не рисуется
    qr_url: str = ""

    fx_shine: bool = True
    fx_glow: bool = True
    fx_float: bool = True
    fx_underline: bool = True
    promo_pulse: bool = True

    anim_in: str = "slide_up"
    anim_out: str = "reverse"
    in_dur: float = 0.7
    hold: float = 4.5
    out_dur: float = 0.5
    fps: int = 30
    #: период пробега блика, с
    shine_period: float = 3.0
    #: во сколько раз этот рендер меньше настоящего кадра (1.0 — реальный рендер).
    #: Нужен предпросмотру: минимальный размер QR задан в абсолютных пикселях.
    preview_scale: float = 1.0

    @property
    def duration(self) -> float:
        """Полная длительность одного показа."""
        return self.in_dur + self.hold + self.out_dur


# --------------------------------------------------------------------------- #
#  Внутренние структуры раскладки
# --------------------------------------------------------------------------- #


@dataclass
class _Run:
    """Фрагмент строки подписи со своим стилем."""

    kind: str                       # text | chip | flags
    text: str = ""
    key: str = ""
    font: ImageFont.FreeTypeFont | None = None
    color: gfx.RGB = (255, 255, 255)
    alpha: float = 1.0
    w: int = 0
    h: int = 0
    x: int = 0
    y: int = 0
    imgs: list[Image.Image] = field(default_factory=list)


@dataclass
class _Box:
    """Прямоугольник в координатах плашки (пиксели итогового размера)."""

    x: int = 0
    y: int = 0
    w: int = 0
    h: int = 0

    @property
    def cx(self) -> float:
        """Центр по X."""
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        """Центр по Y."""
        return self.y + self.h / 2


# --------------------------------------------------------------------------- #
#  Баннер
# --------------------------------------------------------------------------- #


class Banner:
    """Раскладка и покадровый рендер рекламного блока."""

    def __init__(self, spec: BannerSpec) -> None:
        self.spec = spec
        self.pal_from = gfx.hex_to_rgb(spec.pal.get("from", "#7C3AED"))
        self.pal_to = gfx.hex_to_rgb(spec.pal.get("to", "#06B6D4"))
        self.col_text = gfx.hex_to_rgb(spec.pal.get("text", "#FFFFFF"))
        self.col_accent = gfx.hex_to_rgb(spec.pal.get("accent", "#A5F3FC"))

        # фон плашки полупрозрачный: считаем эффективный цвет поверх нейтрального
        # серого кадра и подгоняем акцент/текст под минимальный контраст
        plate_mid = gfx.lerp_color(self.pal_from, self.pal_to, 0.5)
        self.eff_bg = gfx.mix_over(plate_mid, (128, 128, 128), spec.opacity)
        self.col_accent = gfx.ensure_contrast(self.col_accent, self.eff_bg, 3.0)
        self.col_text = gfx.ensure_contrast(self.col_text, self.eff_bg, 3.6)
        #: цвета значка немного затемнены — так он отделяется от плашки
        self.badge_from = gfx.lerp_color(self.pal_from, (0, 0, 0), 0.17)
        self.badge_to = gfx.lerp_color(self.pal_to, (0, 0, 0), 0.17)

        #: выбранный стиль блока
        self.st = styles.by_id(spec.style)
        #: базовая единица раскладки — «высота плашки» в пикселях
        self.U = max(24.0, spec.video_h * spec.height_pct * self.st.height_scale)
        #: отступ сверху/снизу считается от высоты, боковой — от ширины,
        #: иначе поднятая плашка теряла бы ширину
        self.margin = int(round(spec.video_h * spec.margin_pct))
        self.margin_x = int(round(spec.video_w * spec.margin_x_pct))

        self._icon_box = _Box()
        self._chip_box: _Box | None = None
        self._underline: tuple[int, int, int] | None = None   # x, y, w
        self._speed_box: _Box | None = None
        self._accent_bar: _Box | None = None
        self.split_w = 0
        self._runs: list[_Run] = []
        self._headline_font: ImageFont.FreeTypeFont | None = None
        self._headline_text = ""
        self._headline_pos = (0, 0)
        self._headline_base = 0
        self._headline_line_h = 0
        self._headline_lines: list[str] = []
        self._sub_base = 0
        self._sub_size = 0
        self._extras: list[tuple[str, _Box]] = []
        self._cta_font: ImageFont.FreeTypeFont | None = None
        self._qr_img: Image.Image | None = None

        if spec.layout == "card":
            self._layout_card()
        else:
            self._layout_bar()

        self.shadow_blur = self.U * 0.16
        self.shadow_pad = gfx.shadow_padding(self.shadow_blur)

        self._static_bg: Image.Image | None = None
        self._static_text: Image.Image | None = None
        self._plate_mask: Image.Image | None = None
        self._typed_cache: dict[int, Image.Image] = {}
        self._chip_cache: Image.Image | None = None
        self._glow_cache: Image.Image | None = None
        self._shine_grid: np.ndarray | None = None
        self._shine_mask: np.ndarray | None = None

        self._compute_band()

    # ------------------------------------------------------------------ #
    #  Раскладка
    # ------------------------------------------------------------------ #

    def _max_plate_width(self) -> int:
        """Максимально допустимая ширина плашки."""
        if self.st.full_width:
            return self.spec.video_w
        return max(64, self.spec.video_w - 2 * self.margin_x)

    def _fonts_for_bar(self) -> tuple[int, int]:
        """Кегли заголовка и подписи для горизонтальной плашки."""
        avail = self.U * 0.70                    # высота текстовой зоны
        if self.spec.subline:
            gap = avail * 0.09
            return int((avail - gap) * 0.58), int((avail - gap) * 0.42 * 0.95)
        return int(avail * 0.80), 0

    def _build_runs(self, size: int, accent_ok: bool = True) -> list[_Run]:
        """Строит стилизованные фрагменты подписи."""
        from .templates import split_runs

        spec = self.spec
        if not spec.subline or size <= 0:
            return []
        base = fonts.load(spec.font, size, 500)
        runs: list[_Run] = []
        for kind, raw in split_runs(spec.subline):
            if kind == "text":
                if raw.strip() or raw:
                    runs.append(_Run("text", raw, "", base, self.col_text, 0.88))
                continue
            value = spec.ctx.get(kind, "")
            if not value:
                continue
            if kind == "promo" and spec.show_promo_chip:
                mono = fonts.load(spec.mono_font, int(size * 0.92), 700)
                runs.append(_Run("chip", value, kind, mono, self.col_accent, 1.0))
            elif kind in ("domain", "price", "tg", "promo", "discount") and accent_ok:
                bold = fonts.load(spec.font, size, 700)
                runs.append(_Run("text", value, kind, bold, self.col_accent, 1.0))
            else:
                runs.append(_Run("text", value, kind, base, self.col_text, 0.88))

        if spec.show_flags and spec.flags:
            runs.append(_Run("text", "  ·  ", "", base, self.col_text, 0.6))
            fh = max(6, int(size * 0.78))
            imgs = [icons.flag(c, int(fh * 1.5), fh) for c in spec.flags[:5]]
            runs.append(_Run("flags", "", "flags", None, self.col_text, 1.0, imgs=imgs))
        return self._measure_runs(runs, size)

    def _measure_runs(self, runs: list[_Run], size: int) -> list[_Run]:
        """Проставляет ширину и высоту каждому фрагменту."""
        for r in runs:
            if r.kind == "text" and r.font is not None:
                r.w = fonts.text_width(r.text, r.font)
                r.h = size
            elif r.kind == "chip" and r.font is not None:
                pad = int(size * 0.44)
                r.h = int(size * 1.50)
                r.w = fonts.text_width(r.text, r.font) + pad * 2
            elif r.kind == "flags":
                gap = max(1, int(size * 0.18))
                r.w = sum(i.width for i in r.imgs) + gap * max(0, len(r.imgs) - 1)
                r.h = r.imgs[0].height if r.imgs else 0
        return runs

    def _runs_width(self, runs: Sequence[_Run]) -> int:
        """Суммарная ширина фрагментов."""
        return sum(r.w for r in runs)

    def _fit_runs(self, size: int, max_w: int, min_ratio: float = 0.68) -> tuple[list[_Run], int]:
        """Подбирает кегль подписи так, чтобы все фрагменты влезли в ширину.

        Сначала уменьшается кегль (не ниже ``min_ratio`` от исходного), и лишь
        затем :meth:`_trim_runs` режет текст многоточием.

        Returns:
            Кортеж (фрагменты, итоговый кегль).
        """
        if size <= 0:
            return [], size
        cur = size
        min_size = max(8, int(size * min_ratio))
        runs = self._build_runs(cur)
        while self._runs_width(runs) > max_w and cur > min_size:
            over = self._runs_width(runs) / max(1, max_w)
            nxt = max(min_size, int(cur / max(1.02, over ** 0.85)))
            if nxt >= cur:
                nxt = cur - 1
            cur = nxt
            runs = self._build_runs(cur)
        return self._trim_runs(runs, max_w), cur

    def _trim_runs(self, runs: list[_Run], max_w: int) -> list[_Run]:
        """Убирает необязательные хвосты (флаги), затем режет текст многоточием."""
        while self._runs_width(runs) > max_w and any(r.kind == "flags" for r in runs):
            for i in range(len(runs) - 1, -1, -1):
                if runs[i].kind == "flags":
                    del runs[i]
                    if i - 1 >= 0 and runs[i - 1].kind == "text" and not runs[i - 1].text.strip(" ·"):
                        del runs[i - 1]
                    break
        if self._runs_width(runs) <= max_w:
            return runs
        # сокращаем самый широкий текстовый фрагмент
        over = self._runs_width(runs) - max_w
        text_runs = [r for r in runs if r.kind == "text" and r.font is not None and r.text.strip()]
        if not text_runs:
            return runs
        widest = max(text_runs, key=lambda r: r.w)
        target = max(0, widest.w - over)
        widest.text = fonts.truncate(widest.text, widest.font, target)  # type: ignore[arg-type]
        widest.w = fonts.text_width(widest.text, widest.font)           # type: ignore[arg-type]
        return runs

    def _cta_metrics(self, size: int) -> tuple[int, int, ImageFont.FreeTypeFont] | None:
        """Размеры кнопки CTA с учётом стиля."""
        spec, st = self.spec, self.st
        if st.cta == "none" or not (spec.show_cta and spec.cta):
            return None
        if st.cta == "arrow":
            d = int(self.U * 0.52)
            return d, d, fonts.load(spec.font, max(8, int(d * 0.50)), 700)
        f = fonts.load(spec.font, max(8, int(self.U * 0.22)), 700)
        if st.cta == "link":
            return (fonts.text_width(spec.cta, f) + int(self.U * 0.08),
                    int(self.U * 0.40), f)
        h = int(self.U * 0.44)
        w = fonts.text_width(spec.cta, f) + int(self.U * 0.42)
        return w, h, f

    def _build_single_line_runs(self, h_size: int, s_size: int) -> list[_Run]:
        """Фрагменты для стиля «одной строкой»: заголовок и подпись подряд."""
        spec = self.spec
        runs: list[_Run] = []
        if spec.headline:
            hf = fonts.load(spec.font, h_size, 800)
            runs.append(_Run("text", spec.headline, "headline", hf, self.col_text, 1.0))
        sub = self._build_runs(s_size)
        if runs and sub:
            sep = fonts.load(spec.font, s_size, 500)
            runs.append(_Run("text", "  ·  ", "", sep, self.col_text, 0.5))
        runs += sub
        return self._measure_runs(runs, s_size)

    def _fit_single_line(self, h_size: int, s_size: int,
                         max_w: int) -> tuple[list[_Run], int, int]:
        """Подбирает кегли строки так, чтобы она влезла в ширину блока."""
        cur_h, cur_s = h_size, s_size
        runs = self._build_single_line_runs(cur_h, cur_s)
        lo_h, lo_s = max(9, int(h_size * 0.55)), max(8, int(s_size * 0.55))
        for _ in range(20):
            width = self._runs_width(runs)
            if width <= max_w or cur_h <= lo_h:
                break
            k = max(0.86, min(0.97, max_w / max(1, width)))
            cur_h = max(lo_h, int(cur_h * k))
            cur_s = max(lo_s, int(cur_s * k))
            runs = self._build_single_line_runs(cur_h, cur_s)
        return self._trim_runs(runs, max_w), cur_h, cur_s

    def _layout_bar(self) -> None:
        """Раскладка горизонтальной плашки.

        Ради читаемого QR плашку иногда приходится делать выше. Если код в итоге
        всё равно не поместился, раскладка пересчитывается с исходной высотой —
        иначе блок остался бы раздутым без причины.
        """
        base_u = self.U
        spec = self.spec
        if spec.qr_url:
            need = math.ceil(self._qr_need() / 0.86)
            limit = spec.video_h * 0.22
            if need <= limit:                       # иначе QR не влезет ни при какой высоте
                self.U = max(self.U, need)
        self._layout_bar_once()
        if self._qr_img is None and self.U > base_u:
            self.U = base_u
            self._layout_bar_once()

    def _layout_bar_once(self) -> None:
        """Один проход раскладки горизонтальной плашки под выбранный стиль."""
        spec, st = self.spec, self.st
        self._qr_img = None
        self._underline = None
        self._chip_box = None
        self._speed_box = None
        self._accent_bar = None
        self.split_w = 0
        U = self.U
        self.plate_h = int(round(U))
        if st.corner == "pill":
            self.radius = self.plate_h // 2
        elif st.corner == "sharp":
            self.radius = 0
        else:
            self.radius = int(U * 0.22)

        side_pad = int(U * (0.30 if st.corner == "sharp" else 0.22))
        gap = int(U * 0.22)
        self.icon_size = 0 if st.icon_shape == "none" else int(U * st.icon_scale)
        icon_gap = gap if self.icon_size else 0
        if st.bg == "split":
            self.split_w = side_pad * 2 + self.icon_size
            icon_gap = gap

        if st.single_line:
            h_size, s_size = int(U * 0.40), int(U * 0.32)
        else:
            h_size, s_size = self._fonts_for_bar()
        self._sub_size = s_size

        # правый блок: QR → индикатор скорости → CTA
        extras: list[tuple[str, int, int]] = []
        qr_box = self._prepare_qr(int(U * 0.86))
        if qr_box:
            extras.append(("qr", qr_box, qr_box))
        if spec.show_speed:
            extras.append(("speed", int(U * 0.92), int(U * 0.52)))
        cta = self._cta_metrics(s_size or h_size)
        if cta:
            extras.append(("cta", cta[0], cta[1]))

        left_block = self.split_w if st.bg == "split" else side_pad + self.icon_size
        # Если места под текст не хватает даже при минимальном кегле, отбрасываем
        # необязательные элементы по возрастанию важности: лучше без индикатора,
        # чем с заголовком «Твой траф…».
        min_h = max(9, int(h_size * 0.55))
        avail = self._max_plate_width() - left_block - side_pad - icon_gap
        need_text = min(avail, fonts.text_width(
            spec.headline, fonts.load(spec.font, min_h, 800)))
        for name in ("speed", "qr", "cta"):
            extras_w = sum(w for _, w, _ in extras) + gap * len(extras)
            if avail - extras_w >= need_text:
                break
            for i, (n, _w, _h) in enumerate(extras):
                if n == name:
                    LOG.info("Элемент «%s» пропущен: под заголовок нужно %d px, "
                             "свободно %d px", n, need_text, avail - extras_w)
                    del extras[i]
                    if n == "qr":
                        self._qr_img = None
                    break

        extras_w = sum(w for _, w, _ in extras) + gap * len(extras)
        bar_w = int(U * 0.06) if st.accent_bar else 0
        bar_gap = int(U * 0.18) if st.accent_bar else 0
        reserved = left_block + side_pad + icon_gap + bar_w + bar_gap + extras_w
        text_max = max(int(U * 1.2), self._max_plate_width() - reserved)

        if st.single_line:
            runs, h_used, s_used = self._fit_single_line(h_size, s_size, text_max)
            self._headline_font = fonts.load(spec.font, h_used, 800)
            self._headline_text = ""          # заголовок нарисован фрагментом строки
            self._runs, self._sub_size = runs, s_used
            head_w, runs_w = 0, self._runs_width(runs)
        else:
            hf, htext = fonts.fit(spec.headline, spec.font, text_max, h_size, 800,
                                  min_size=min_h)
            self._headline_font, self._headline_text = hf, htext
            runs, s_size = self._fit_runs(s_size, text_max) if s_size else ([], 0)
            self._sub_size = s_size
            self._runs = runs
            head_w, runs_w = fonts.text_width(htext, hf), self._runs_width(runs)

        text_w = max(head_w, runs_w)
        if st.full_width:
            plate_w = self._max_plate_width()
        else:
            plate_w = min(self._max_plate_width(), reserved + text_w)
            plate_w = max(plate_w, int(U * 3.0))
        self.plate_w = int(plate_w)

        # --- вертикальная раскладка по базовым линиям шрифтов ---
        hf = self._headline_font
        assert hf is not None
        asc_h, desc_h = hf.getmetrics()
        if st.single_line or not runs:
            block_h = asc_h + desc_h
            line_gap = asc_s = desc_s = 0
        else:
            sf = fonts.load(spec.font, self._sub_size, 500)
            asc_s, desc_s = sf.getmetrics()
            line_gap = int(h_size * 0.30)
            block_h = asc_h + line_gap + asc_s + desc_s
        top = int((self.plate_h - block_h) / 2)

        # --- горизонтальное размещение ---
        icon_x = side_pad
        if st.bg == "split":
            icon_x = int((self.split_w - self.icon_size) / 2)
        tx = left_block + icon_gap + bar_w + bar_gap
        if st.align == "center" and not extras:
            group_w = self.icon_size + icon_gap + bar_w + bar_gap + text_w
            x0 = max(side_pad, int((self.plate_w - group_w) / 2))
            icon_x = x0
            tx = x0 + self.icon_size + icon_gap + bar_w + bar_gap

        if self.icon_size:
            self._icon_box = _Box(icon_x, int((self.plate_h - self.icon_size) / 2),
                                  self.icon_size, self.icon_size)
        else:
            self._icon_box = _Box(0, 0, 0, 0)
        if st.accent_bar:
            bh = int(self.plate_h * 0.56)
            self._accent_bar = _Box(tx - bar_w - bar_gap,
                                    int((self.plate_h - bh) / 2), bar_w, bh)

        self._headline_base = top + asc_h
        hx = tx + (int((text_w - head_w) / 2) if st.align == "center" else 0)
        self._headline_pos = (hx, self._headline_base)
        if st.single_line:
            self._sub_base = self._headline_base
            rx = tx + (int((text_w - runs_w) / 2) if st.align == "center" else 0)
            self._place_runs(runs, rx, self._sub_base, self._sub_size)
        elif runs:
            self._sub_base = self._headline_base + line_gap + asc_s
            rx = tx + (int((text_w - runs_w) / 2) if st.align == "center" else 0)
            self._place_runs(runs, rx, self._sub_base, self._sub_size)
        else:
            self._sub_base = 0

        # --- правый блок ---
        x = self.plate_w - side_pad
        self._extras: list[tuple[str, _Box]] = []
        for name, w, h in reversed(extras):
            x -= w
            self._extras.append((name, _Box(x, int((self.plate_h - h) / 2), w, h)))
            x -= gap
        self._cta_font = cta[2] if cta else None
        for name, box in self._extras:
            if name == "speed":
                self._speed_box = box

    def _layout_card(self) -> None:
        """Раскладка вертикальной карточки (для 9:16)."""
        spec = self.spec
        U = self.U
        pad = int(U * 0.34)
        gap = int(U * 0.24)
        self.radius = int(U * 0.26)
        self.icon_size = int(U * 1.05)

        max_w = min(self._max_plate_width(), int(spec.video_w * 0.66))
        card_w = min(max_w, max(int(U * 3.2), int(spec.video_w * 0.52)))
        self.plate_w = int(card_w)
        inner = self.plate_w - 2 * pad

        h_size = int(U * 0.42)
        s_size = int(U * 0.28)
        self._sub_size = s_size

        hf, lines = self._fit_headline_lines(spec.headline, h_size, inner)
        self._headline_font, self._headline_lines = hf, lines
        self._headline_text = " ".join(lines)

        runs, s_size = self._fit_runs(s_size, inner)
        self._sub_size = s_size
        self._runs = runs

        cta = self._cta_metrics(s_size)
        asc_h, desc_h = hf.getmetrics()

        y = pad
        self._icon_box = _Box(int((self.plate_w - self.icon_size) / 2), y,
                              self.icon_size, self.icon_size)
        y += self.icon_size + gap
        self._headline_line_h = int((asc_h + desc_h) * 1.04)
        self._headline_base = y + asc_h
        self._headline_pos = (pad, self._headline_base)
        y = self._headline_base + (len(lines) - 1) * self._headline_line_h + desc_h
        if runs:
            sf = fonts.load(spec.font, s_size, 500)
            asc_s, desc_s = sf.getmetrics()
            y += int(s_size * 0.34)
            self._sub_base = y + asc_s
            rw = self._runs_width(runs)
            self._place_runs(runs, int((self.plate_w - rw) / 2), self._sub_base, s_size)
            y = self._sub_base + desc_s

        self._extras = []
        if spec.show_speed:
            sw, sh = int(inner * 0.82), int(U * 0.52)
            y += gap
            box = _Box(int((self.plate_w - sw) / 2), y, sw, sh)
            self._extras.append(("speed", box))
            self._speed_box = box
            y += sh
        qr_box = self._prepare_qr(int(U * 1.35), max_size=inner, allow_grow=True)
        if qr_box:
            y += gap
            self._extras.append(("qr", _Box(int((self.plate_w - qr_box) / 2), y,
                                            qr_box, qr_box)))
            y += qr_box
        if cta:
            y += gap
            w, h, f = cta
            self._extras.append(("cta", _Box(int((self.plate_w - w) / 2), y, w, h)))
            self._cta_font = f
            y += h
        else:
            self._cta_font = None
        self.plate_h = int(y + pad)

    def _prepare_qr(self, box: int, max_size: int | None = None,
                    allow_grow: bool = False) -> int:
        """Готовит QR-код точно под размер бокса.

        Код рисуется сразу в целевом размере (модули кратны пикселям) — после
        масштабирования готовой картинки он переставал сканироваться.

        Returns:
            Реальную сторону кода в пикселях или 0, если читаемый код не влезает.
        """
        url = self.spec.qr_url
        if not url:
            return 0
        need = int(self._qr_need())      # округление вниз: 0.5 px роли не играет
        size = max(box, need) if allow_grow else box
        if max_size is not None:
            size = min(size, max_size)
        if size < need:
            LOG.warning(
                "QR-код пропущен: для ссылки нужно минимум %d px, доступно %d px "
                "(увеличьте высоту блока или отключите UTM-метку)", need, size)
            return 0
        modules = qr_mod.qr_module_count(url)
        scale = max(0.01, self.spec.preview_scale)
        # код всегда генерируется в «настоящих» пикселях и с целым числом
        # пикселей на модуль — после интерполяции он перестаёт сканироваться
        real_px = max(modules, int(round(size / scale)) // modules * modules)
        img = qr_mod.make_qr(url, real_px)
        if img is not None and img.width != size:
            img = img.resize((size, size), Image.NEAREST)
        self._qr_img = img
        return size

    def _qr_need(self) -> float:
        """Минимальный размер QR в пикселях текущего рендера."""
        return (qr_mod.min_scannable_size(self.spec.qr_url)
                * max(0.01, self.spec.preview_scale))

    def _fit_headline_lines(self, text: str, size: int, inner: int,
                            max_lines: int = 2) -> tuple[ImageFont.FreeTypeFont, list[str]]:
        """Подбирает кегль заголовка карточки так, чтобы он влез без обрезки.

        Returns:
            Кортеж (шрифт, строки). Если даже минимальный кегль не помогает,
            последняя строка будет сокращена многоточием.
        """
        want = " ".join(text.split())
        min_size = max(9, int(size * 0.55))
        cur = max(min_size, int(size))
        hf = fonts.load(self.spec.font, cur, 800)
        lines = fonts.wrap(text, hf, inner, max_lines=max_lines)
        while cur > min_size and " ".join(lines) != want:
            cur = max(min_size, int(cur * 0.92))
            hf = fonts.load(self.spec.font, cur, 800)
            lines = fonts.wrap(text, hf, inner, max_lines=max_lines)
        return hf, lines

    def _place_runs(self, runs: list[_Run], x0: int, base: int, size: int) -> None:
        """Расставляет фрагменты по X относительно базовой линии ``base``."""
        x = x0
        for r in runs:
            r.x = x
            if r.key == "domain" and self.spec.fx_underline:
                self._underline = (x, base + int(size * 0.22), r.w)
            if r.kind == "chip":
                r.y = int(base - size * CAP_RATIO / 2 - r.h / 2)
                self._chip_box = _Box(x, r.y, r.w, r.h)
            elif r.kind == "flags":
                r.y = int(base - size * CAP_RATIO / 2 - r.h / 2)
            x += r.w

    # ------------------------------------------------------------------ #
    #  Геометрия ленты-оверлея
    # ------------------------------------------------------------------ #

    def _compute_band(self) -> None:
        """Считает размер и положение оверлейной ленты в кадре.

        Лента — минимальный прямоугольник, в котором плашка помещается на всех
        фазах анимации. Чем он меньше, тем меньше данных уходит в ffmpeg.
        """
        spec = self.spec
        self.slide_dist = int(min(self.plate_h * 1.15, spec.video_h * 0.32))

        permanent = spec.out_dur <= 0.001
        vertical = spec.anim_in == "slide_up" or (
            spec.anim_out == "fade_down" and not permanent)
        horizontal = spec.anim_in == "slide_side"

        room_v = int(self.plate_h * 0.05) + int(self.U * 0.10)
        room_h = int(self.plate_w * 0.05)
        up_extra = int(self.slide_dist * 0.20) if vertical else 0
        down_extra = self.slide_dist if vertical else 0

        pos = spec.position
        if pos in ("bottom", "bottom_left", "bottom_right"):
            py = spec.video_h - self.margin - self.plate_h
        elif pos in ("top", "top_left", "top_right"):
            py = self.margin
        else:
            py = int((spec.video_h - self.plate_h) / 2)

        if pos.endswith("_left"):
            px = self.margin_x
        elif pos.endswith("_right"):
            px = spec.video_w - self.margin_x - self.plate_w
        else:
            px = int((spec.video_w - self.plate_w) / 2)

        top = self.shadow_pad + room_v + up_extra
        bottom = self.shadow_pad + room_v + down_extra
        self.plate_top_in_band = top
        self.band_h = _even(self.plate_h + top + bottom)
        self.band_y = py - top

        if horizontal:
            self.band_x = 0
            self.band_w = _even(spec.video_w)
            self.plate_x_in_band = max(0, px)
        else:
            side = self.shadow_pad + room_h
            self.band_x = px - side
            self.band_w = _even(self.plate_w + side * 2)
            self.plate_x_in_band = side

    # ------------------------------------------------------------------ #
    #  Статичные слои
    # ------------------------------------------------------------------ #

    def _make_plate_mask(self, width: int | None = None) -> Image.Image:
        """Маска скруглённой плашки (при ``width`` — усечённая, для unfold)."""
        w = self.plate_w if width is None else max(self.radius * 2, int(width))
        return gfx.rounded_rect_mask((w, self.plate_h), self.radius, ss=SS)

    def _build_static_bg(self) -> Image.Image:
        """Фон плашки: тень, подложка выбранного стиля, блик и обводка."""
        spec, st = self.spec, self.st
        pad = self.shadow_pad
        W, H = self.plate_w + 2 * pad, self.plate_h + 2 * pad
        out = Image.new("RGBA", (W, H), (0, 0, 0, 0))

        mask = self._make_plate_mask()
        self._plate_mask = mask

        shadow = gfx.shadow_from_mask(mask, self.shadow_blur, alpha=115)
        sp = gfx.shadow_padding(self.shadow_blur)
        out.alpha_composite(shadow, (pad - sp, pad - sp + int(self.U * 0.07)))

        opacity = max(0.0, min(1.0, spec.opacity * st.opacity_scale))
        size = (self.plate_w, self.plate_h)
        if st.bg == "solid":
            fill = Image.new("RGB", size, self.pal_from).convert("RGBA")
        elif st.bg in ("glass", "outline", "split"):
            # тёмное стекло: цвет палитры уведён почти в чёрный
            c1 = gfx.lerp_color(self.pal_from, (6, 8, 14), 0.86)
            c2 = gfx.lerp_color(self.pal_to, (6, 8, 14), 0.78)
            fill = gfx.linear_gradient(size, c1, c2, spec.grad_angle).convert("RGBA")
        else:
            fill = gfx.linear_gradient(size, self.pal_from, self.pal_to,
                                       spec.grad_angle).convert("RGBA")
        base_a = np.asarray(mask, np.float32) * opacity
        fill.putalpha(Image.fromarray(base_a.astype(np.uint8), "L"))

        if st.bg == "split" and self.split_w > 0:
            grad = gfx.linear_gradient(size, self.pal_from, self.pal_to,
                                       spec.grad_angle).convert("RGBA")
            left = np.asarray(mask, np.float32).copy()
            left[:, self.split_w:] = 0.0
            grad.putalpha(Image.fromarray(
                np.clip(left * max(opacity, 0.96), 0, 255).astype(np.uint8), "L"))
            fill = Image.alpha_composite(fill, grad)

        if st.bg != "outline":
            # верхний «стеклянный» блик
            h = self.plate_h
            prof = np.clip(np.linspace(46.0, 0.0, max(2, int(h * 0.55))), 0, 255)
            col = np.zeros((h, 1), np.float32)
            col[: prof.size, 0] = prof
            hi = np.repeat(col, self.plate_w, axis=1) * (np.asarray(mask, np.float32) / 255.0)
            fill = Image.alpha_composite(
                fill, gfx.tint(Image.fromarray(hi.astype(np.uint8), "L"), (255, 255, 255), 1.0))

        rim_w = max(1, int(self.U * (st.border or 0.014)))
        rim = gfx.stroke_mask(mask, rim_w)
        rim_col = self.col_accent if st.border_color == "accent" else (255, 255, 255)
        rim_alpha = 0.95 if st.bg == "outline" else (0.60 if st.border_color == "accent" else 0.24)
        fill = Image.alpha_composite(fill, gfx.tint(rim, rim_col, rim_alpha))

        out.alpha_composite(fill, (pad, pad))
        return out

    def _draw_runs(self, tlayer: Image.Image, tmask: Image.Image, runs: Iterable[_Run],
                   base: int, size: int, skip_chip: bool = True) -> None:
        """Рисует фрагменты подписи, выравнивая их по базовой линии."""
        dl = ImageDraw.Draw(tlayer)
        dm = ImageDraw.Draw(tmask)
        for r in runs:
            if r.kind == "text" and r.font is not None:
                fill = r.color + (int(255 * r.alpha),)
                dl.text((r.x, base), r.text, font=r.font, fill=fill, anchor="ls")
                dm.text((r.x, base), r.text, font=r.font, fill=255, anchor="ls")
            elif r.kind == "flags":
                gap = max(1, int(size * 0.18))
                x = r.x
                for im in r.imgs:
                    tlayer.alpha_composite(im, (x, r.y))
                    x += im.width + gap
            elif r.kind == "chip" and not skip_chip:
                self._draw_chip(tlayer, r, base, size, 1.0)

    def _draw_chip(self, target: Image.Image, run: _Run, base: int, size: int,
                   scale: float) -> None:
        """Рисует «чип» промокода (рамка + моноширинный текст) с масштабом."""
        w, h = run.w, run.h
        chip = self._chip_cache
        if chip is None:
            chip = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
            m = gfx.rounded_rect_mask((w * SS, h * SS), h * SS // 2, ss=1)
            chip = Image.alpha_composite(chip, gfx.tint(m, self.col_accent, 0.22))
            border = gfx.stroke_mask(m, max(1, int(size * 0.09 * SS)))
            chip = Image.alpha_composite(chip, gfx.tint(border, self.col_accent, 0.95))
            if run.font is not None:
                big = fonts.load(self.spec.mono_font, run.font.size * SS, 700)
                ImageDraw.Draw(chip).text(
                    (w * SS / 2, h * SS / 2), run.text, font=big,
                    fill=self.col_accent + (255,), anchor="mm")
            self._chip_cache = chip
        nw = max(1, int(round(w * scale)))
        nh = max(1, int(round(h * scale)))
        chip = chip.resize((nw, nh), Image.LANCZOS)
        cx = run.x + w / 2
        cy = run.y + h / 2
        target.alpha_composite(chip, (int(cx - chip.width / 2), int(cy - chip.height / 2)))

    def _build_static_text(self, chars: int | None = None) -> Image.Image:
        """Слой текста, CTA, флагов и QR (без динамических элементов)."""
        spec = self.spec
        layer = Image.new("RGBA", (self.plate_w, self.plate_h), (0, 0, 0, 0))
        tmask = Image.new("L", (self.plate_w, self.plate_h), 0)
        dl, dm = ImageDraw.Draw(layer), ImageDraw.Draw(tmask)

        hf = self._headline_font
        assert hf is not None
        if spec.layout == "card":
            x, base = self._headline_pos
            inner = self.plate_w - 2 * x
            for i, line in enumerate(self._headline_lines):
                lw = fonts.text_width(line, hf)
                lx = x + int((inner - lw) / 2)
                ly = base + i * self._headline_line_h
                dl.text((lx, ly), line, font=hf, fill=self.col_text + (255,), anchor="ls")
                dm.text((lx, ly), line, font=hf, fill=255, anchor="ls")
        else:
            text = self._headline_text
            if chars is not None:
                text = text[:chars]
            dl.text(self._headline_pos, text, font=hf, fill=self.col_text + (255,), anchor="ls")
            dm.text(self._headline_pos, text, font=hf, fill=255, anchor="ls")

        runs = self._runs
        if chars is not None:
            rest = max(0, chars - len(self._headline_text))
            runs = _cut_runs(runs, rest)
        if runs:
            self._draw_runs(layer, tmask, runs, self._sub_base, self._sub_size)

        if self._accent_bar is not None:
            bar = self._accent_bar
            r = max(1, bar.w // 2)
            ImageDraw.Draw(layer).rounded_rectangle(
                (bar.x, bar.y, bar.x + bar.w, bar.y + bar.h), radius=r,
                fill=self.col_accent + (235,))

        for name, box in self._extras:
            if name == "cta" and self._cta_font is not None:
                self._draw_cta(layer, box)
            elif name == "qr" and self._qr_img is not None:
                layer.alpha_composite(self._qr_img, (box.x, box.y))

        # мягкая тень под текстом — читаемость на светлом видео
        sh = tmask.filter(ImageFilter.GaussianBlur(radius=max(1.0, self.U * 0.016)))
        shadow = gfx.tint(sh, (0, 0, 0), 0.55)
        base = Image.new("RGBA", layer.size, (0, 0, 0, 0))
        base.alpha_composite(shadow, (0, max(1, int(self.U * 0.014))))
        base.alpha_composite(layer)
        return base

    def _draw_cta(self, layer: Image.Image, box: _Box) -> None:
        """Рисует призыв к действию: кнопку, стрелку в круге или ссылку."""
        st = self.st
        f = self._cta_font
        if f is None:
            return
        dark = gfx.lerp_color(self.pal_from, (0, 0, 0), 0.46)

        if st.cta == "arrow":
            m = gfx.circle_mask(box.w, ss=SS)
            btn = Image.new("RGBA", (box.w, box.h), (0, 0, 0, 0))
            btn = Image.alpha_composite(btn, gfx.tint(m, self.col_accent, 0.96))
            ImageDraw.Draw(btn).text((box.w / 2, box.h / 2), "→", font=f,
                                     fill=dark + (255,), anchor="mm")
            layer.alpha_composite(btn, (box.x, box.y))
            return

        if st.cta == "link":
            d = ImageDraw.Draw(layer)
            asc, desc = f.getmetrics()
            base = box.y + (box.h + asc - desc) // 2
            d.text((box.x, base), self.spec.cta, font=f,
                   fill=self.col_accent + (255,), anchor="ls")
            w = fonts.text_width(self.spec.cta, f)
            lw = max(1, int(self.U * 0.014))
            y = base + int(self.U * 0.06)
            d.rounded_rectangle((box.x, y, box.x + w, y + lw), radius=lw // 2,
                                fill=self.col_accent + (235,))
            return

        m = gfx.rounded_rect_mask((box.w, box.h), box.h // 2, ss=SS)
        pill = Image.new("RGBA", (box.w, box.h), (0, 0, 0, 0))
        pill = Image.alpha_composite(pill, gfx.tint(m, (255, 255, 255), 0.94))
        d = ImageDraw.Draw(pill)
        tw = fonts.text_width(self.spec.cta, f)
        asc, desc = f.getmetrics()
        d.text(((box.w - tw) / 2, (box.h - asc - desc) / 2), self.spec.cta,
               font=f, fill=dark + (255,))
        layer.alpha_composite(pill, (box.x, box.y))

    # ------------------------------------------------------------------ #
    #  Динамические элементы
    # ------------------------------------------------------------------ #

    def _shine_layer(self, t: float) -> Image.Image | None:
        """Диагональный светлый блик, проезжающий по плашке."""
        period = max(1.2, self.spec.shine_period)
        p = (t % period) / period
        travel = 0.85                     # доля периода, занятая пробегом
        if p > travel:
            return None
        u = p / travel
        w, h = self.plate_w, self.plate_h
        band = max(6, int(w * 0.13))
        centre = -band + u * (w + band * 2)
        if self._shine_grid is None:
            xs = np.arange(w, dtype=np.float32)[None, :]
            ys = np.arange(h, dtype=np.float32)[:, None]
            self._shine_grid = xs + (ys - h / 2) * 0.55      # наклон блика
            m = np.asarray(self._plate_mask, np.float32) / 255.0
            for name, box in self._extras:      # QR не засвечиваем — он должен сканироваться
                if name == "qr":
                    m[max(0, box.y - 2):box.y + box.h + 2,
                      max(0, box.x - 2):box.x + box.w + 2] = 0.0
            self._shine_mask = m
        d = self._shine_grid - centre
        prof = np.clip(1.0 - np.abs(d) / band, 0.0, 1.0) ** 2 * 122.0
        return gfx.tint(
            Image.fromarray((prof * self._shine_mask).astype(np.uint8), "L"),
            (255, 255, 255), 1.0)

    def _glow_layer(self, t: float) -> Image.Image:
        """Мягкое свечение вокруг иконки."""
        b = self._icon_box
        phase = 0.5 + 0.5 * math.sin(t * 2 * math.pi / 1.6)
        if self._glow_cache is None:
            d = int(b.w * 1.35)
            layer = Image.new("RGBA", (self.plate_w, self.plate_h), (0, 0, 0, 0))
            cm = gfx.circle_mask(d, ss=2)
            layer.alpha_composite(gfx.tint(cm, self.col_accent, 0.45),
                                  (int(b.cx - d / 2), int(b.cy - d / 2)))
            self._glow_cache = layer.filter(
                ImageFilter.GaussianBlur(radius=max(2.0, b.w * 0.16)))
        return gfx.scale_alpha(self._glow_cache, 0.35 + 0.40 * phase)

    def _underline_layer(self, progress: float) -> Image.Image | None:
        """Акцентная линия, прорисовывающаяся под доменом."""
        if not self._underline or progress <= 0.0:
            return None
        x, y, w = self._underline
        lw = max(1, int(self._sub_size * 0.11))
        width = max(1, int(w * easing.ease_out_cubic(progress)))
        m = Image.new("L", (self.plate_w, self.plate_h), 0)
        ImageDraw.Draw(m).rounded_rectangle((x, y, x + width, y + lw), radius=lw // 2, fill=255)
        return gfx.tint(m, self.col_accent, 0.95)

    # ------------------------------------------------------------------ #
    #  Кадр
    # ------------------------------------------------------------------ #

    def _phase(self, t: float) -> tuple[str, float]:
        """Возвращает фазу анимации и нормированное время внутри неё."""
        s = self.spec
        if t < s.in_dur:
            return "in", (t / s.in_dur if s.in_dur > 0 else 1.0)
        if t < s.in_dur + s.hold:
            return "hold", ((t - s.in_dur) / s.hold if s.hold > 0 else 1.0)
        v = (t - s.in_dur - s.hold) / s.out_dur if s.out_dur > 0 else 1.0
        return "out", min(1.0, v)

    def _transform(self, name: str, u: float) -> tuple[float, float, float, float, float, float]:
        """Параметры трансформации для анимации входа.

        Returns:
            ``(dx, dy, scale, alpha, blur, reveal)``; ``reveal`` — доля ширины
            плашки, видимая при ``unfold`` (1.0 — вся).
        """
        u = easing.clamp01(u)
        if name == "slide_up":
            return (0.0, (1 - easing.ease_out_back(u, 1.15)) * self.slide_dist,
                    1.0, easing.ease_out_cubic(min(1.0, u * 1.7)), 0.0, 1.0)
        if name == "slide_side":
            dist = self.plate_x_in_band + self.plate_w + self.shadow_pad
            sign = -1.0 if self._side_from_left else 1.0
            return (sign * (1 - easing.ease_out_quint(u)) * dist, 0.0,
                    1.0, easing.ease_out_cubic(min(1.0, u * 2.2)), 0.0, 1.0)
        if name == "pop":
            if u < 0.72:
                s = 0.70 + 0.35 * easing.ease_out_cubic(u / 0.72)
            else:
                s = 1.05 - 0.05 * easing.ease_in_out_sine((u - 0.72) / 0.28)
            return (0.0, 0.0, s, easing.ease_out_cubic(min(1.0, u * 1.8)), 0.0, 1.0)
        if name == "blur_in":
            e = easing.ease_out_cubic(u)
            return (0.0, (1 - e) * self.U * 0.10, 1.0 + 0.035 * (1 - e),
                    easing.ease_out_cubic(min(1.0, u * 1.5)),
                    (1 - e) * self.U * 0.11, 1.0)
        if name == "unfold":
            e = easing.ease_out_cubic(min(1.0, u / 0.72))
            min_rev = ((self._icon_box.x * 2 + max(self.icon_size, int(self.U * 0.6)))
                       / max(1, self.plate_w))
            return (0.0, 0.0, 1.0, easing.ease_out_cubic(min(1.0, u * 3.0)), 0.0,
                    min_rev + (1.0 - min_rev) * e)
        if name == "typewriter":
            e = easing.ease_out_cubic(min(1.0, u / 0.30))
            return (0.0, 0.0, 0.94 + 0.06 * e, e, 0.0, 1.0)
        return (0.0, 0.0, 1.0, easing.ease_out_cubic(u), 0.0, 1.0)

    @property
    def _side_from_left(self) -> bool:
        """Сторона выезда для ``slide_side`` (зависит от позиции плашки)."""
        return not self.spec.position.endswith("_right")

    def frame(self, t: float) -> Image.Image:
        """Кадр анимации в момент ``t`` (RGBA размером с ленту-оверлей)."""
        spec = self.spec
        if self._static_bg is None:
            self._static_bg = self._build_static_bg()
        if self._static_text is None:
            self._static_text = self._build_static_text()

        phase, u = self._phase(t)

        text_alpha = 1.0
        chars: int | None = None
        if phase == "in":
            dx, dy, scale, alpha, blur, reveal = self._transform(spec.anim_in, u)
            if spec.anim_in == "unfold":
                text_alpha = easing.clamp01((t - 0.15) / max(0.12, spec.in_dur - 0.15))
            elif spec.anim_in == "typewriter":
                total = len(self._headline_text) + sum(
                    len(r.text) for r in self._runs if r.kind in ("text", "chip"))
                start = spec.in_dur * 0.28
                p = easing.clamp01((t - start) / max(0.08, spec.in_dur - start))
                chars = int(total * p)
        elif phase == "hold":
            dx = dy = blur = 0.0
            scale = alpha = 1.0
            reveal = 1.0
        else:
            if spec.anim_out == "fade_down":
                e = easing.ease_in_cubic(u)
                dx, dy, scale, blur, reveal = 0.0, e * self.slide_dist * 0.55, 1.0, 0.0, 1.0
                alpha = 1.0 - e
            else:
                dx, dy, scale, alpha, blur, reveal = self._transform(spec.anim_in, 1.0 - u)

        # покачивание
        if spec.fx_float and phase != "in":
            dy += math.sin(t * 2 * math.pi / 2.8) * self.plate_h * 0.022

        # с QR-кодом двигаемся только на целые пиксели: субпиксельная
        # интерполяция размывает модули, и код перестаёт сканироваться
        if self._qr_img is not None:
            dx, dy = round(dx), round(dy)

        plate = self._compose_plate(t, phase, chars, reveal, text_alpha)

        pad = self.shadow_pad
        band = Image.new("RGBA", (self.band_w, self.band_h), (0, 0, 0, 0))
        img = plate
        if blur > 0.4:
            img = img.filter(ImageFilter.GaussianBlur(radius=blur))
        if abs(scale - 1.0) > 0.003:
            nw = max(2, int(round(img.width * scale)))
            nh = max(2, int(round(img.height * scale)))
            img = img.resize((nw, nh), Image.LANCZOS)
        if alpha < 0.998:
            img = gfx.scale_alpha(img, alpha)

        x = self.plate_x_in_band - pad + dx + (plate.width - img.width) / 2
        y = self.plate_top_in_band - pad + dy + (plate.height - img.height) / 2
        _paste_subpixel(band, img, x, y)
        return band

    def _compose_plate(self, t: float, phase: str, chars: int | None,
                       reveal: float, text_alpha: float = 1.0) -> Image.Image:
        """Собирает плашку с динамическими элементами (без общей трансформации)."""
        spec = self.spec
        pad = self.shadow_pad
        assert self._static_bg is not None and self._static_text is not None
        out = self._static_bg.copy()

        content = Image.new("RGBA", (self.plate_w, self.plate_h), (0, 0, 0, 0))

        if spec.fx_glow:
            content.alpha_composite(self._glow_layer(t))

        if self.icon_size:
            content.alpha_composite(self._icon_layer(t), (self._icon_box.x,
                                                          self._icon_box.y))

        if chars is None:
            text_layer = self._static_text
        else:
            text_layer = self._typed_cache.get(chars)
            if text_layer is None:
                text_layer = self._build_static_text(chars)
                if len(self._typed_cache) < 400:
                    self._typed_cache[chars] = text_layer
        if text_alpha < 0.999:
            text_layer = gfx.scale_alpha(text_layer, text_alpha)
        content.alpha_composite(text_layer)

        if chars is not None:
            self._draw_cursor(content, chars, t)

        # промокод-чип с пульсацией
        chip_run = next((r for r in self._runs if r.kind == "chip"), None)
        if chip_run is not None:
            visible = chars is None or chars >= len(self._headline_text) + _runs_prefix_len(
                self._runs, chip_run)
            if visible:
                s = 1.0
                if spec.promo_pulse and phase == "hold":
                    p = (t % 2.0) / 2.0
                    s = 1.0 + 0.04 * (math.sin(p * math.pi * 2) if p < 0.5 else 0.0)
                if text_alpha < 0.999:
                    tmp = Image.new("RGBA", content.size, (0, 0, 0, 0))
                    self._draw_chip(tmp, chip_run, self._sub_base, self._sub_size, s)
                    content.alpha_composite(gfx.scale_alpha(tmp, text_alpha))
                else:
                    self._draw_chip(content, chip_run, self._sub_base, self._sub_size, s)

        if self._speed_box is not None:
            prog = 1.0
            if phase == "in":
                prog = 0.0
            elif phase == "hold":
                prog = easing.ease_out_cubic(min(1.0, (t - spec.in_dur) / 0.8))
            if prog > 0.0:
                sm = icons.speed_meter(self._speed_box.w, self._speed_box.h, prog,
                                       self.pal_to, self.col_accent)
                content.alpha_composite(sm, (self._speed_box.x, self._speed_box.y))

        if spec.fx_underline and phase in ("hold", "out"):
            p = easing.clamp01((t - spec.in_dur - 0.12) / 0.4)
            ul = self._underline_layer(p)
            if ul is not None:
                content.alpha_composite(ul)

        if spec.fx_shine and phase != "in":
            sh = self._shine_layer(t - spec.in_dur)
            if sh is not None:
                content.alpha_composite(sh)

        out.alpha_composite(content, (pad, pad))

        if reveal < 0.999:
            out = self._apply_reveal(out, reveal)
        return out

    def _icon_layer(self, t: float) -> Image.Image:
        """Значок в оформлении выбранного стиля."""
        spec, st = self.spec, self.st
        if st.icon_shape != "bare":
            return icons.render_badge(
                spec.icon, self.icon_size, self.badge_from, self.badge_to,
                self.col_accent, t=t, anim=spec.icon_anim, ss=2,
                angle=spec.grad_angle + 90,
                shape="square" if st.icon_shape == "square" else "circle",
            )
        # «голый» глиф без подложки: слегка пульсирует, чтобы не выглядеть мёртвым
        size = self.icon_size
        scale = 1.0 + 0.05 * math.sin(t * 2 * math.pi / 1.7)
        inner = max(4, int(size * 0.94 * scale))
        gm = icons.glyph_mask(spec.icon, inner, ss=3)
        layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        off = ((size - inner) // 2, (size - inner) // 2)
        shadow = gfx.tint(gm.filter(ImageFilter.GaussianBlur(radius=size * 0.05)),
                          (0, 0, 0), 0.45)
        layer.alpha_composite(shadow, (off[0], off[1] + max(1, int(size * 0.03))))
        layer.alpha_composite(gfx.tint(gm, (255, 255, 255), 1.0), off)
        return layer

    def _draw_cursor(self, content: Image.Image, chars: int, t: float) -> None:
        """Мигающий курсор при анимации ``typewriter``."""
        if (t * 2.0) % 1.0 > 0.5:
            return
        hf = self._headline_font
        assert hf is not None
        if chars <= len(self._headline_text):
            text = self._headline_text[:chars]
            x = self._headline_pos[0] + fonts.text_width(text, hf)
            base = self._headline_base
            size = hf.size
        else:
            rest = chars - len(self._headline_text)
            runs = _cut_runs(self._runs, rest)
            x = (runs[-1].x + runs[-1].w) if runs else (self._runs[0].x if self._runs else 0)
            base = self._sub_base
            size = self._sub_size
        w = max(1, int(size * 0.09))
        top = base - int(size * CAP_RATIO) - int(size * 0.06)
        ImageDraw.Draw(content).rectangle((x + w, top, x + w * 2, base + int(size * 0.08)),
                                          fill=self.col_accent + (230,))

    def _apply_reveal(self, plate: Image.Image, reveal: float) -> Image.Image:
        """Обрезает плашку по ширине скруглённой маской (анимация ``unfold``)."""
        pad = self.shadow_pad
        w = max(max(2, self.radius * 2), int(self.plate_w * easing.clamp01(reveal)))
        m = gfx.rounded_rect_mask((w, self.plate_h), self.radius, ss=SS)
        full = Image.new("L", plate.size, 0)
        full.paste(m, (pad, pad))
        r, g, b, a = plate.split()
        arr = np.asarray(a, np.float32) * (np.asarray(full, np.float32) / 255.0)
        return Image.merge("RGBA", (r, g, b, Image.fromarray(arr.astype(np.uint8), "L")))

    # ------------------------------------------------------------------ #

    def frames(self) -> Iterable[Image.Image]:
        """Последовательность всех кадров показа."""
        n = max(1, int(round(self.spec.duration * self.spec.fps)))
        for i in range(n):
            yield self.frame(i / self.spec.fps)

    def frame_count(self) -> int:
        """Число кадров в клипе баннера."""
        return max(1, int(round(self.spec.duration * self.spec.fps)))


# --------------------------------------------------------------------------- #
#  Утилиты
# --------------------------------------------------------------------------- #


def _cut_runs(runs: Sequence[_Run], chars: int) -> list[_Run]:
    """Возвращает копию списка фрагментов, усечённую до ``chars`` символов."""
    out: list[_Run] = []
    left = max(0, chars)
    for r in runs:
        if left <= 0:
            break
        if r.kind == "flags":
            out.append(r)
            continue
        if len(r.text) <= left:
            out.append(r)
            left -= len(r.text)
        else:
            cut = _Run(r.kind, r.text[:left], r.key, r.font, r.color, r.alpha, 0, r.h, r.x)
            if r.font is not None:
                cut.w = fonts.text_width(cut.text, r.font)
            out.append(cut)
            left = 0
    return out


def _runs_prefix_len(runs: Sequence[_Run], target: _Run) -> int:
    """Число символов во фрагментах до ``target``."""
    n = 0
    for r in runs:
        if r is target:
            break
        n += len(r.text)
    return n


def _even(value: float) -> int:
    """Ближайшее чётное целое не меньше 2."""
    return max(2, int(round(value)) // 2 * 2)


def _paste_subpixel(band: Image.Image, img: Image.Image, x: float, y: float) -> None:
    """Вставляет слой с субпиксельным смещением (для плавного покачивания)."""
    ix, iy = math.floor(x), math.floor(y)
    fx, fy = x - ix, y - iy
    if fx > 0.06 or fy > 0.06:
        pad_img = Image.new("RGBA", (img.width + 2, img.height + 2), (0, 0, 0, 0))
        pad_img.alpha_composite(img, (1, 1))
        img = pad_img.transform(
            pad_img.size, Image.AFFINE, (1, 0, -fx, 0, 1, -fy), resample=Image.BILINEAR)
        ix, iy = ix - 1, iy - 1
    gfx.paste_rgba(band, img, (ix, iy))
