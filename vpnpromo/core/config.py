"""Модели настроек приложения и их сериализация в JSON.

Все настройки приложения описаны дата-классами. Модуль умеет рекурсивно
превращать их в словари (для JSON) и обратно, терпимо относясь к отсутствующим
или лишним ключам — это позволяет расширять конфиг без поломки старых пресетов.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import os
import typing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, get_args, get_origin

LOG = logging.getLogger(__name__)

#: Корень пакета (каталог vpnpromo/) — от него считаются пути к ресурсам.
PKG_ROOT = Path(__file__).resolve().parent.parent


def app_dir() -> Path:
    """Каталог, рядом с которым лежит приложение.

    В обычном запуске — корень пакета, в сборке PyInstaller — каталог с
    исполняемым файлом. Здесь ищутся ``bin/`` и пишутся логи.
    """
    import sys

    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return PKG_ROOT


def resource_path(*parts: str) -> Path:
    """Возвращает путь к ресурсу пакета с учётом сборки PyInstaller one-file.

    В собранном exe данные распаковываются во временный каталог ``sys._MEIPASS``,
    поэтому пути к шрифтам и шаблонам нужно считать динамически.
    """
    import sys

    base = Path(getattr(sys, "_MEIPASS", PKG_ROOT))
    p = base.joinpath(*parts)
    if p.exists():
        return p
    return PKG_ROOT.joinpath(*parts)


# --------------------------------------------------------------------------- #
#  Вспомогательные структуры
# --------------------------------------------------------------------------- #


@dataclass
class Range:
    """Диапазон числового параметра с флагом включения.

    Используется во вкладке «Уникализация»: чекбокс + два слайдера min/max.
    """

    enabled: bool = False
    min: float = 0.0
    max: float = 0.0

    def clamped(self) -> tuple[float, float]:
        """Возвращает (min, max) с гарантией ``min <= max``."""
        lo, hi = float(self.min), float(self.max)
        return (lo, hi) if lo <= hi else (hi, lo)


# --------------------------------------------------------------------------- #
#  Разделы конфигурации
# --------------------------------------------------------------------------- #


@dataclass
class BrandConfig:
    """Данные рекламируемого сервиса. Подставляются в плейсхолдеры шаблонов."""

    brand: str = "MyVPN"
    domain: str = "myvpn.io"
    telegram: str = "@myvpn_bot"
    promo: str = "START30"
    discount: str = "30% на первый месяц"
    price: str = "99 ₽/мес"
    link: str = "https://myvpn.io"
    servers: str = "60+"
    countries: list[str] = field(default_factory=lambda: ["NL", "DE", "US", "TR"])
    color_from: str = "#2AABEE"
    color_to: str = "#5B5BF7"
    use_brand_colors: bool = False

    def placeholders(self) -> dict[str, str]:
        """Словарь подстановок для строк шаблонов."""
        return {
            "brand": self.brand,
            "domain": self.domain,
            "tg": self.telegram,
            "promo": self.promo,
            "price": self.price,
            "discount": self.discount,
            "link": self.link,
            "servers": self.servers,
        }


@dataclass
class AdConfig:
    """Настройки анимированного рекламного блока."""

    enabled: bool = True
    #: id шаблонов из templates.json, участвующих в выборе (мультивыбор)
    template_ids: list[str] = field(default_factory=list)
    #: "bar" — горизонтальная плашка, "card" — вертикальная карточка, "auto" — по аспекту видео
    layout: str = "auto"
    #: стили блока из :mod:`core.styles`; пусто — разрешены все
    styles: list[str] = field(default_factory=list)
    #: допустимые позиции: bottom, top, bottom_left, bottom_right, top_left, top_right, center
    positions: list[str] = field(default_factory=lambda: ["bottom"])
    anim_in: list[str] = field(default_factory=list)
    anim_out: list[str] = field(default_factory=list)

    #: постоянный показ: блок появляется в начале и висит до конца ролика
    permanent: bool = False
    shows_min: int = 1
    shows_max: int = 3
    hold_min: float = 3.0
    hold_max: float = 6.0
    in_dur_min: float = 0.5
    in_dur_max: float = 0.9
    out_dur_min: float = 0.4
    out_dur_max: float = 0.7
    #: «мёртвая зона» в начале и конце ролика, где реклама не показывается
    edge_guard: float = 1.5

    #: высота плашки в долях высоты кадра
    height_pct_min: float = 0.09
    height_pct_max: float = 0.12
    #: отступ от верхнего/нижнего края кадра в долях высоты
    margin_pct: float = 0.04
    #: отступ от боковых краёв в долях ширины (задаёт максимальную ширину блока)
    margin_x_pct: float = 0.04
    margin_jitter: float = 0.02
    #: прозрачность подложки плашки
    opacity_min: float = 0.82
    opacity_max: float = 0.95

    #: список TTF (имена файлов из assets/fonts), из которых выбирается шрифт
    fonts: list[str] = field(default_factory=list)
    #: принудительная иконка (пусто → берётся из шаблона)
    icon: str = ""
    icon_anim: str = ""

    # --- VPN-специфичные элементы (переключатели) ---
    show_promo: bool = True
    show_price: bool = True
    show_cta: bool = True
    show_qr: bool = False
    qr_utm: bool = True
    show_flags: bool = False
    show_speed: bool = False
    promo_pulse: bool = True

    # --- постоянные эффекты во время hold ---
    fx_shine: bool = True
    fx_glow: bool = True
    fx_float: bool = True
    fx_underline: bool = True

    #: пользовательские тексты; пустой список → берутся из шаблона
    headline_override: list[str] = field(default_factory=list)
    subline_override: list[str] = field(default_factory=list)
    cta_override: str = ""

    #: частота кадров рендера баннера (fps оверлея)
    fps: int = 30


@dataclass
class WatermarkConfig:
    """Настройки постоянного вотермарка."""

    enabled: bool = True
    mode: str = "text"  # text | image
    text: str = "{domain}"
    image_path: str = ""
    with_icon: bool = True
    icon: str = "shield"
    #: угол: top_left, top_right, bottom_left, bottom_right; либо "random"
    corner: str = "bottom_right"
    margin_pct: float = 0.035
    size_pct: float = 0.035
    opacity: float = 0.45
    opacity_jitter: float = 0.05
    font: str = "Inter.ttf"
    color: str = "#FFFFFF"
    shadow: bool = True
    fade_in: float = 1.5
    #: «кочующий» вотермарк
    roam: bool = False
    roam_interval: float = 12.0
    roam_fade: float = 0.4


@dataclass
class MetaConfig:
    """Настройки подмены метаданных контейнера."""

    enabled: bool = True
    strip_source: bool = True
    write_device: bool = True
    write_datetime: bool = True
    date_from: str = "2024-01-01"
    date_to: str = "2025-12-31"
    write_location: bool = False
    lat: float = 55.7558
    lon: float = 37.6173
    radius_km: float = 25.0
    shuffle_tags: bool = True
    randomize_handler: bool = True
    #: убрать тег ``encoder=LavfXX`` (-fflags +bitexact) — его иначе не подменить
    strip_encoder: bool = True
    #: пресеты устройств; каждый — dict(make, model, android_model, os, encoder, manufacturer)
    devices: list[dict[str, str]] = field(default_factory=list)
    titles: list[str] = field(default_factory=list)
    artists: list[str] = field(default_factory=list)
    comments: list[str] = field(default_factory=list)


@dataclass
class UniqueConfig:
    """Настройки уникализации выходных копий."""

    zoom: Range = field(default_factory=lambda: Range(True, 1.0, 1.03))
    shift: Range = field(default_factory=lambda: Range(True, -0.005, 0.005))
    rotate: Range = field(default_factory=lambda: Range(True, -0.4, 0.4))
    brightness: Range = field(default_factory=lambda: Range(True, -0.03, 0.03))
    contrast: Range = field(default_factory=lambda: Range(True, 0.97, 1.03))
    saturation: Range = field(default_factory=lambda: Range(True, 0.96, 1.05))
    gamma: Range = field(default_factory=lambda: Range(True, 0.98, 1.02))
    hue: Range = field(default_factory=lambda: Range(True, -3.0, 3.0))
    noise: Range = field(default_factory=lambda: Range(True, 2, 7))
    sharpen: Range = field(default_factory=lambda: Range(True, 0.2, 0.45))
    trim_start: Range = field(default_factory=lambda: Range(True, 0.0, 0.4))
    trim_end: Range = field(default_factory=lambda: Range(True, 0.0, 0.4))
    crf_jitter: Range = field(default_factory=lambda: Range(True, -2, 2))
    hflip: bool = False
    randomize_ad: bool = True
    meta: MetaConfig = field(default_factory=MetaConfig)
    #: глобальный seed; вместе с именем файла и индексом копии даёт seed копии
    seed: int = 0


@dataclass
class OutputConfig:
    """Настройки вывода и кодирования."""

    out_dir: str = ""
    name_template: str = "{name}_vpn_{n}"
    no_overwrite: bool = True
    copies: int = 1
    crf: int = 21
    preset: str = "veryfast"
    hwaccel: bool = False
    hwaccel_encoder: str = "auto"
    workers: int = max(1, (os.cpu_count() or 4) // 2)
    audio_bitrate: str = "160k"
    write_csv: bool = True
    ffmpeg_path: str = ""
    ffprobe_path: str = ""
    container: str = "mp4"


@dataclass
class AppConfig:
    """Корневой объект настроек приложения."""

    brand: BrandConfig = field(default_factory=BrandConfig)
    ad: AdConfig = field(default_factory=AdConfig)
    watermark: WatermarkConfig = field(default_factory=WatermarkConfig)
    unique: UniqueConfig = field(default_factory=UniqueConfig)
    output: OutputConfig = field(default_factory=OutputConfig)

    # ------------------------------------------------------------------ #
    def to_dict(self) -> dict[str, Any]:
        """Сериализует конфиг в обычный словарь."""
        return dataclasses.asdict(self)

    def save(self, path: str | os.PathLike[str]) -> None:
        """Сохраняет конфиг в JSON-файл (UTF-8, с отступами)."""
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_text(
            json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
        )
        tmp.replace(p)
        LOG.debug("Конфиг сохранён: %s", p)

    @classmethod
    def load(cls, path: str | os.PathLike[str]) -> "AppConfig":
        """Загружает конфиг из JSON. При ошибке возвращает дефолтный конфиг."""
        p = Path(path)
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except FileNotFoundError:
            LOG.info("Файл настроек не найден (%s), используются значения по умолчанию", p)
            return default_config()
        except (json.JSONDecodeError, OSError) as exc:
            LOG.warning("Не удалось прочитать %s: %s. Используются значения по умолчанию", p, exc)
            return default_config()
        return cls.from_dict(data)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AppConfig":
        """Собирает конфиг из словаря, дополняя недостающее дефолтами."""
        base = default_config()
        merged = _from_dict(cls, data, base)
        assert isinstance(merged, AppConfig)
        merged.validate()
        return merged

    # ------------------------------------------------------------------ #
    def validate(self) -> list[str]:
        """Чинит очевидно некорректные значения, возвращает список правок."""
        fixes: list[str] = []
        a = self.ad
        if a.shows_min < 1:
            a.shows_min, fixes = 1, fixes + ["shows_min < 1"]
        if a.shows_max < a.shows_min:
            a.shows_max = a.shows_min
            fixes.append("shows_max < shows_min")
        if a.hold_max < a.hold_min:
            a.hold_min, a.hold_max = a.hold_max, a.hold_min
            fixes.append("hold: min/max переставлены")
        if a.height_pct_max < a.height_pct_min:
            a.height_pct_min, a.height_pct_max = a.height_pct_max, a.height_pct_min
            fixes.append("height_pct: min/max переставлены")
        a.height_pct_min = max(0.03, min(0.5, a.height_pct_min))
        a.height_pct_max = max(0.03, min(0.5, a.height_pct_max))
        a.fps = max(10, min(60, int(a.fps)))
        if not a.positions:
            a.positions = ["bottom"]
            fixes.append("positions пуст")

        o = self.output
        o.crf = max(0, min(51, int(o.crf)))
        o.workers = max(1, min(8, int(o.workers)))
        o.copies = max(1, min(20, int(o.copies)))
        if o.preset not in FFMPEG_PRESETS:
            o.preset = "veryfast"
            fixes.append("неизвестный preset")

        w = self.watermark
        w.opacity = max(0.0, min(1.0, w.opacity))
        w.size_pct = max(0.01, min(0.3, w.size_pct))

        if fixes:
            LOG.debug("Конфиг поправлен: %s", "; ".join(fixes))
        return fixes


FFMPEG_PRESETS = (
    "ultrafast",
    "superfast",
    "veryfast",
    "faster",
    "fast",
    "medium",
    "slow",
)

#: Позиции рекламного блока, доступные в GUI.
AD_POSITIONS = (
    "bottom",
    "top",
    "center",
    "bottom_left",
    "bottom_right",
    "top_left",
    "top_right",
)

#: Углы для вотермарка.
CORNERS = ("top_left", "top_right", "bottom_left", "bottom_right")

#: Поддерживаемые расширения входных видео.
VIDEO_EXTS = (".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".mpg", ".mpeg", ".ts")


# --------------------------------------------------------------------------- #
#  Рекурсивная десериализация дата-классов
# --------------------------------------------------------------------------- #


def _from_dict(cls: type, data: Any, base: Any) -> Any:
    """Рекурсивно накладывает ``data`` на образец ``base`` нужного типа.

    Неизвестные ключи игнорируются, отсутствующие берутся из ``base``.
    """
    if not dataclasses.is_dataclass(cls) or not isinstance(data, dict):
        return data if data is not None else base

    hints = typing.get_type_hints(cls)
    kwargs: dict[str, Any] = {}
    for f in dataclasses.fields(cls):
        cur = getattr(base, f.name)
        if f.name not in data:
            kwargs[f.name] = cur
            continue
        raw = data[f.name]
        ftype = hints.get(f.name, Any)
        kwargs[f.name] = _coerce(ftype, raw, cur)
    return cls(**kwargs)


def _coerce(ftype: Any, raw: Any, cur: Any) -> Any:
    """Приводит значение из JSON к типу поля дата-класса."""
    origin = get_origin(ftype)
    if origin is typing.Union:  # Optional[...] и прочие Union
        args = [a for a in get_args(ftype) if a is not type(None)]
        if len(args) == 1:
            return _coerce(args[0], raw, cur) if raw is not None else None
        return raw
    if dataclasses.is_dataclass(ftype):
        return _from_dict(ftype, raw, cur)
    if origin in (list, tuple) and isinstance(raw, list):
        (inner,) = get_args(ftype) or (Any,)
        if dataclasses.is_dataclass(inner):
            proto = inner()
            return [_from_dict(inner, x, proto) for x in raw]
        return list(raw)
    if ftype is bool:
        return bool(raw)
    if ftype is int and isinstance(raw, (int, float, str)):
        try:
            return int(float(raw))
        except (TypeError, ValueError):
            return cur
    if ftype is float and isinstance(raw, (int, float, str)):
        try:
            return float(raw)
        except (TypeError, ValueError):
            return cur
    if ftype is str:
        return "" if raw is None else str(raw)
    return raw


# --------------------------------------------------------------------------- #
#  Дефолты
# --------------------------------------------------------------------------- #

#: Реалистичные пресеты устройств для подмены метаданных.
DEFAULT_DEVICES: list[dict[str, str]] = [
    {
        "platform": "apple", "make": "Apple", "model": "iPhone 15 Pro",
        "manufacturer": "Apple", "os": "17.5.1", "software": "17.5.1",
    },
    {
        "platform": "apple", "make": "Apple", "model": "iPhone 14",
        "manufacturer": "Apple", "os": "16.7.8", "software": "16.7.8",
    },
    {
        "platform": "apple", "make": "Apple", "model": "iPhone 13",
        "manufacturer": "Apple", "os": "16.6", "software": "16.6",
    },
    {
        "platform": "android", "make": "samsung", "model": "SM-S911B",
        "manufacturer": "samsung", "os": "14", "software": "S911BXXU3BWKA",
    },
    {
        "platform": "android", "make": "Xiaomi", "model": "2211133G",
        "manufacturer": "Xiaomi", "os": "14", "software": "MIUI-V14.0.5",
    },
    {
        "platform": "android", "make": "Google", "model": "Pixel 8",
        "manufacturer": "Google", "os": "14", "software": "UD1A.230803.041",
    },
]

DEFAULT_TITLES = [
    "video", "clip", "movie", "IMG", "VID", "rec", "media", "shot",
]
DEFAULT_ARTISTS = [
    "", "user", "camera", "mobile", "editor",
]
DEFAULT_COMMENTS = [
    "", "shared", "edited", "camera roll", "saved",
]


def default_output_dir() -> str:
    """Папка вывода по умолчанию — ``~/VPNPromoOut``.

    В сохранённых пресетах путь оставляется пустым: он машинозависим и не должен
    «переезжать» вместе с пресетом на другой компьютер.
    """
    return str(Path.home() / "VPNPromoOut")


def default_config() -> AppConfig:
    """Конфиг по умолчанию (бренд-блок заполнен дефолтными значениями)."""
    cfg = AppConfig()
    cfg.unique.meta.devices = [dict(d) for d in DEFAULT_DEVICES]
    cfg.unique.meta.titles = list(DEFAULT_TITLES)
    cfg.unique.meta.artists = list(DEFAULT_ARTISTS)
    cfg.unique.meta.comments = list(DEFAULT_COMMENTS)
    cfg.ad.fonts = ["Inter.ttf", "Montserrat.ttf", "Manrope.ttf"]
    cfg.ad.anim_in = ["slide_up", "pop", "blur_in", "unfold", "slide_side", "typewriter"]
    cfg.ad.anim_out = ["reverse", "fade_down"]
    cfg.output.out_dir = default_output_dir()
    return cfg


def user_config_dir() -> Path:
    """Каталог пользовательских настроек и пресетов приложения."""
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    elif os.uname().sysname == "Darwin":  # type: ignore[attr-defined]
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    d = base / "VPNPromoStudio"
    d.mkdir(parents=True, exist_ok=True)
    return d


def presets_dir() -> Path:
    """Каталог пользовательских пресетов."""
    d = user_config_dir() / "presets"
    d.mkdir(parents=True, exist_ok=True)
    return d


def settings_path() -> Path:
    """Путь к файлу автосохранения настроек GUI."""
    return user_config_dir() / "settings.json"
