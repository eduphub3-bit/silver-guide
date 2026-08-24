"""Стили рекламного блока — структурно разные варианты одной и той же плашки.

Палитра, шрифт и анимация меняют блок косметически; стиль меняет саму
конструкцию: форму, тип подложки, значок, кнопку и выравнивание. Благодаря
этому копии одного ролика отличаются не только цветом.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Style:
    """Набор параметров внешнего вида горизонтального блока."""

    id: str
    name: str

    #: форма углов: ``pill`` (радиус = высота/2), ``soft``, ``sharp``
    corner: str = "pill"
    #: растянуть блок на всю ширину кадра
    full_width: bool = False

    #: подложка: gradient | glass | outline | solid | split
    bg: str = "gradient"
    #: толщина обводки в долях базовой высоты (0 — тонкий блик по умолчанию)
    border: float = 0.0
    #: цвет обводки: white | accent
    border_color: str = "white"
    #: множитель непрозрачности подложки
    opacity_scale: float = 1.0

    #: значок: circle | square | bare | none
    icon_shape: str = "circle"
    #: размер значка в долях базовой высоты
    icon_scale: float = 0.68

    #: выравнивание содержимого: left | center
    align: str = "left"
    #: заголовок и подпись в одну строку
    single_line: bool = False
    #: акцентная полоска слева от текста
    accent_bar: bool = False

    #: кнопка: pill | arrow | link | none
    cta: str = "pill"

    #: множитель высоты блока
    height_scale: float = 1.0


#: Готовые стили. Порядок влияет только на вид списка в интерфейсе.
STYLES: tuple[Style, ...] = (
    Style(
        id="pill", name="Пилюля",
        corner="pill", bg="gradient", icon_shape="circle", cta="pill",
    ),
    Style(
        id="glass", name="Стекло",
        corner="soft", bg="glass", border=0.014, border_color="accent",
        icon_shape="circle", cta="arrow", opacity_scale=0.92,
    ),
    Style(
        id="ribbon", name="Лента во всю ширину",
        corner="sharp", full_width=True, bg="gradient",
        icon_shape="bare", icon_scale=0.56, align="center", cta="none",
        height_scale=0.82,
    ),
    Style(
        id="split", name="Цветной блок слева",
        corner="soft", bg="split", icon_shape="bare", icon_scale=0.56,
        cta="arrow", opacity_scale=0.95,
    ),
    Style(
        id="outline", name="Только обводка",
        corner="pill", bg="outline", border=0.030, border_color="accent",
        icon_shape="square", cta="link", opacity_scale=0.42,
    ),
    Style(
        id="solid", name="Сплошной цвет",
        corner="soft", bg="solid", border=0.010, border_color="white",
        icon_shape="square", cta="pill",
    ),
    Style(
        id="bold", name="Одной строкой",
        corner="soft", bg="gradient", icon_shape="circle", icon_scale=0.74,
        single_line=True, accent_bar=True, cta="none", height_scale=0.92,
    ),
)

#: Идентификаторы стилей.
STYLE_IDS: tuple[str, ...] = tuple(s.id for s in STYLES)

_BY_ID = {s.id: s for s in STYLES}

#: Стиль по умолчанию.
DEFAULT = STYLES[0]


def by_id(style_id: str) -> Style:
    """Возвращает стиль по идентификатору; для неизвестного — стиль по умолчанию."""
    return _BY_ID.get(style_id or "", DEFAULT)


def labels() -> list[tuple[str, str]]:
    """Пары ``(id, название)`` для выпадающих списков интерфейса."""
    return [(s.id, s.name) for s in STYLES]
