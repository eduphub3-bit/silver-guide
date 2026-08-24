"""Генерация QR-кода со ссылкой и UTM-меткой."""

from __future__ import annotations

import functools
import logging
import re
import unicodedata
from urllib.parse import quote, urlparse, urlunparse

import qrcode
from PIL import Image
from qrcode.constants import ERROR_CORRECT_M

from . import gfx

LOG = logging.getLogger(__name__)

#: Тихая зона вокруг кода в модулях (по стандарту — минимум 4).
QUIET_ZONE = 4

#: Минимальный размер модуля в пикселях, при котором код уверенно сканируется
#: после сжатия h264.
MIN_MODULE_PX = 3

#: Максимальная длина ``utm_source``: чем короче ссылка, тем крупнее модули.
UTM_MAX_LEN = 24

#: Транслитерация кириллицы — не даёт ссылке распухнуть от %-кодирования.
_TRANSLIT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
    "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "h", "ц": "c", "ч": "ch", "ш": "sh", "щ": "sch", "ъ": "",
    "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
}


def slugify(value: str) -> str:
    """Приводит имя файла к короткому ASCII-слагу для ``utm_source``."""
    text = unicodedata.normalize("NFKD", (value or "").strip().lower())
    out = []
    for ch in text:
        if ch in _TRANSLIT:
            out.append(_TRANSLIT[ch])
        elif ch.isalnum() and ch.isascii():
            out.append(ch)
        elif ch in " _-.":
            out.append("_")
    slug = re.sub(r"_+", "_", "".join(out)).strip("_")
    return slug[:UTM_MAX_LEN] or "video"


def build_url(link: str, utm_source: str = "", utm: bool = True) -> str:
    """Собирает целевую ссылку, при необходимости добавляя UTM-метку.

    Args:
        link: базовая ссылка (можно без схемы — подставится ``https://``).
        utm_source: значение ``utm_source`` (обычно имя исходного файла).
        utm: добавлять ли метку.
    """
    raw = (link or "").strip()
    if not raw:
        return ""
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", raw):
        raw = "https://" + raw
    if not utm or not utm_source:
        return raw
    parts = urlparse(raw)
    src = quote(slugify(utm_source), safe="")
    query = f"{parts.query}&utm_source={src}" if parts.query else f"utm_source={src}"
    return urlunparse(parts._replace(query=query))


def make_qr(
    url: str,
    size: int,
    fg: gfx.RGB = (0, 0, 0),
    bg: gfx.RGB = (255, 255, 255),
    radius_ratio: float = 0.10,
    pad_ratio: float = 0.0,
) -> Image.Image | None:
    """Рисует QR-код на белой скруглённой подложке.

    Тихая зона — 4 модуля, уровень коррекции ``M``. Итоговый размер точно равен
    ``size``, при этом модули остаются кратными пикселям (без «мыла»).

    Args:
        url: кодируемая строка.
        size: сторона итогового квадрата в пикселях.
        fg: цвет модулей, ``bg`` — цвет подложки.
        radius_ratio: скругление подложки в долях стороны.
        pad_ratio: дополнительное поле подложки сверх тихой зоны.

    Returns:
        RGBA-изображение или ``None``, если ссылка пуста.
    """
    if not url:
        return None
    size = max(24, int(size))
    qr = qrcode.QRCode(
        version=None,
        error_correction=ERROR_CORRECT_M,
        box_size=1,
        border=QUIET_ZONE,
    )
    qr.add_data(url)
    qr.make(fit=True)
    matrix = qr.get_matrix()          # уже включает тихую зону
    n = len(matrix)

    extra = int(round(size * pad_ratio))
    inner = max(n, size - extra * 2)
    box = max(1, inner // n)          # целое число пикселей на модуль
    code_px = box * n

    img = Image.new("RGB", (code_px, code_px), bg)
    px = img.load()
    for y, row in enumerate(matrix):
        for x, on in enumerate(row):
            if on:
                for dy in range(box):
                    for dx in range(box):
                        px[x * box + dx, y * box + dy] = fg

    plate = Image.new("RGB", (size, size), bg)
    plate.paste(img, ((size - code_px) // 2, (size - code_px) // 2))
    out = plate.convert("RGBA")
    out.putalpha(gfx.rounded_rect_mask((size, size), int(size * radius_ratio), ss=4))
    return out


@functools.lru_cache(maxsize=64)
def qr_module_count(url: str) -> int:
    """Число модулей в стороне QR-кода, включая тихую зону."""
    qr = qrcode.QRCode(error_correction=ERROR_CORRECT_M, box_size=1, border=QUIET_ZONE)
    qr.add_data(url)
    qr.make(fit=True)
    return len(qr.get_matrix())


def min_scannable_size(url: str, module_px: int = MIN_MODULE_PX) -> int:
    """Минимальный размер QR в пикселях, при котором он ещё сканируется."""
    return qr_module_count(url) * max(1, int(module_px))


def fits(url: str, box_px: int, module_px: int = MIN_MODULE_PX) -> bool:
    """Помещается ли читаемый QR в квадрат ``box_px``."""
    return box_px >= min_scannable_size(url, module_px)
