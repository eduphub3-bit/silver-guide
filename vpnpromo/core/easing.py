"""Функции сглаживания для анимаций баннера.

Все функции принимают ``t`` в диапазоне 0..1 и возвращают значение 0..1
(``ease_out_back`` может выходить за 1 — это и есть овершут).
"""

from __future__ import annotations

import math

__all__ = [
    "linear", "ease_out_cubic", "ease_in_cubic", "ease_out_back",
    "ease_in_out_sine", "ease_out_quint", "ease_in_out_cubic", "clamp01",
    "EASINGS",
]


def clamp01(t: float) -> float:
    """Ограничивает значение диапазоном 0..1."""
    return 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)


def linear(t: float) -> float:
    """Линейное изменение."""
    return clamp01(t)


def ease_out_cubic(t: float) -> float:
    """Быстрый старт, мягкое торможение."""
    t = clamp01(t)
    return 1 - (1 - t) ** 3


def ease_in_cubic(t: float) -> float:
    """Мягкий старт, быстрый финиш."""
    t = clamp01(t)
    return t ** 3


def ease_in_out_cubic(t: float) -> float:
    """Плавно в обе стороны."""
    t = clamp01(t)
    return 4 * t ** 3 if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2


def ease_out_quint(t: float) -> float:
    """Резкое торможение — для «прилипающих» движений."""
    t = clamp01(t)
    return 1 - (1 - t) ** 5


def ease_out_back(t: float, overshoot: float = 1.35) -> float:
    """Торможение с перелётом за целевое значение (эффект пружины)."""
    t = clamp01(t)
    c3 = overshoot + 1
    return 1 + c3 * (t - 1) ** 3 + overshoot * (t - 1) ** 2


def ease_in_out_sine(t: float) -> float:
    """Синусоидальное сглаживание — для покачиваний и пульсаций."""
    t = clamp01(t)
    return -(math.cos(math.pi * t) - 1) / 2


#: Реестр функций сглаживания по имени.
EASINGS = {
    "linear": linear,
    "ease_out_cubic": ease_out_cubic,
    "ease_in_cubic": ease_in_cubic,
    "ease_in_out_cubic": ease_in_out_cubic,
    "ease_out_quint": ease_out_quint,
    "ease_out_back": ease_out_back,
    "ease_in_out_sine": ease_in_out_sine,
}
