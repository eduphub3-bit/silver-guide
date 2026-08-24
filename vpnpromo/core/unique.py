"""Уникализация: детерминированный вывод всех случайных параметров из seed.

Один и тот же ``seed`` всегда даёт один и тот же результат — это нужно и для
воспроизводимости, и для тестов. Seed копии считается из имени исходного файла,
глобального seed из настроек и индекса копии.
"""

from __future__ import annotations

import hashlib
import logging
import math
import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import styles as style_mod
from . import templates as tpl_mod
from .banner import ANIMS_IN, ANIMS_OUT, BannerSpec
from .config import AD_POSITIONS, AppConfig, Range
from .ffmpeg_cmd import VisualTweaks
from .probe import VideoInfo

LOG = logging.getLogger(__name__)


def stable_seed(name: str, global_seed: int, copy_index: int) -> int:
    """Детерминированный 63-битный seed для конкретной копии файла."""
    raw = f"{name}|{int(global_seed)}|{int(copy_index)}".encode("utf-8")
    return int.from_bytes(hashlib.blake2b(raw, digest_size=8).digest(), "big") >> 1


def _pick(rng: random.Random, r: Range, default: float) -> float:
    """Значение из диапазона, если он включён, иначе значение по умолчанию."""
    if not r.enabled:
        return default
    lo, hi = r.clamped()
    return rng.uniform(lo, hi) if hi > lo else lo


# --------------------------------------------------------------------------- #
#  План одной копии
# --------------------------------------------------------------------------- #


@dataclass
class CopyPlan:
    """Все параметры одной выходной копии, выведенные из seed."""

    seed: int
    copy_index: int

    tweaks: VisualTweaks = field(default_factory=VisualTweaks)
    trim_start: float = 0.0
    trim_end: float = 0.0
    crf: int = 21

    metadata: dict[str, str] = field(default_factory=dict)
    handler_video: str = ""
    handler_audio: str = ""

    template_id: str = ""
    palette: dict[str, str] = field(default_factory=dict)
    font: str = "Inter.ttf"
    icon: str = "shield_check"
    icon_anim: str = "pulse"
    layout: str = "bar"
    style: str = "pill"
    position: str = "bottom"
    anim_in: str = "slide_up"
    anim_out: str = "reverse"
    radius_style: str = "pill"
    grad_angle: float = 28.0
    shine_period: float = 3.0

    headline: str = ""
    subline: str = ""
    cta: str = ""

    starts: list[float] = field(default_factory=list)
    hold: float = 4.5
    in_dur: float = 0.7
    out_dur: float = 0.5
    height_pct: float = 0.11
    margin_pct: float = 0.04
    margin_x_pct: float = 0.04
    opacity: float = 0.90

    def banner_duration(self) -> float:
        """Длительность одного показа баннера."""
        return self.in_dur + self.hold + self.out_dur

    def summary(self) -> str:
        """Строка для CSV-отчёта."""
        times = ", ".join(f"{s:.2f}" for s in self.starts)
        return (f"шаблон={self.template_id} стиль={self.style} "
                f"палитра={self.palette.get('from','')}→"
                f"{self.palette.get('to','')} анимация={self.anim_in}/{self.anim_out} "
                f"позиция={self.position} показы=[{times}] hold={self.hold:.2f}")


# --------------------------------------------------------------------------- #
#  Метаданные
# --------------------------------------------------------------------------- #


def _random_datetime(rng: random.Random, date_from: str, date_to: str) -> datetime:
    """Случайная дата-время в заданном диапазоне (UTC)."""
    def parse(s: str, fallback: datetime) -> datetime:
        try:
            return datetime.strptime(s.strip()[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except (ValueError, AttributeError):
            return fallback

    a = parse(date_from, datetime(2024, 1, 1, tzinfo=timezone.utc))
    b = parse(date_to, datetime(2025, 12, 31, tzinfo=timezone.utc))
    if b < a:
        a, b = b, a
    span = int((b - a).total_seconds()) or 1
    return a + timedelta(seconds=rng.randrange(span))


def _random_location(rng: random.Random, lat: float, lon: float, radius_km: float) -> str:
    """Случайная точка в радиусе от заданной, в формате ISO 6709."""
    r = radius_km * math.sqrt(rng.random()) / 111.0
    ang = rng.uniform(0, 2 * math.pi)
    dlat = r * math.cos(ang)
    dlon = r * math.sin(ang) / max(0.05, math.cos(math.radians(lat)))
    la, lo = lat + dlat, lon + dlon
    return f"{la:+09.4f}{lo:+010.4f}/"


def build_metadata(cfg: AppConfig, rng: random.Random, src_name: str) -> tuple[dict[str, str], str, str]:
    """Формирует набор новых метаданных и имена хендлеров дорожек.

    Returns:
        (теги, handler_name видео, handler_name аудио).
    """
    meta = cfg.unique.meta
    if not meta.enabled:
        return {}, "", ""

    tags: dict[str, str] = {}
    devices = meta.devices or [{}]
    dev = dict(rng.choice(devices))

    titles = meta.titles or ["video"]
    tags["title"] = f"{rng.choice(titles)}_{rng.randrange(1000, 99999)}"
    artists = meta.artists or [""]
    artist = rng.choice(artists)
    if artist:
        tags["artist"] = artist
    tags["album"] = rng.choice(titles).capitalize()
    comments = meta.comments or [""]
    comment = rng.choice(comments)
    if comment:
        tags["comment"] = comment

    if meta.write_device and dev:
        make = dev.get("make", "")
        model = dev.get("model", "")
        soft = dev.get("software") or dev.get("os", "")
        tags["make"] = make
        tags["model"] = model
        if dev.get("platform") == "apple":
            # именно так подписывают ролики камеры iOS
            tags["com.apple.quicktime.make"] = make
            tags["com.apple.quicktime.model"] = model
            tags["com.apple.quicktime.software"] = soft
        else:
            tags["com.android.version"] = dev.get("os", "")
            tags["com.android.manufacturer"] = dev.get("manufacturer", "")
            tags["com.android.model"] = model

    if meta.write_datetime:
        dt = _random_datetime(rng, meta.date_from, meta.date_to)
        tags["creation_time"] = dt.strftime("%Y-%m-%dT%H:%M:%S.000000Z")
        if dev.get("platform") == "apple" and meta.write_device:
            offset = rng.choice(["+0300", "+0200", "+0100", "+0000", "-0500"])
            tags["com.apple.quicktime.creationdate"] = dt.strftime(
                "%Y-%m-%dT%H:%M:%S") + offset

    if meta.write_location:
        tags["location"] = _random_location(rng, meta.lat, meta.lon, meta.radius_km)
        tags["location-eng"] = tags["location"]

    tags = {k: v for k, v in tags.items() if v}

    if meta.shuffle_tags:
        keys = list(tags)
        rng.shuffle(keys)
        # часть необязательных тегов иногда выбрасываем — отпечаток контейнера
        optional = {"album", "comment", "artist", "location-eng", "make", "model"}
        keys = [k for k in keys if k not in optional or rng.random() > 0.35]
        tags = {k: tags[k] for k in keys}

    hv = ha = ""
    if meta.randomize_handler:
        pool = ["VideoHandle", "Core Media Video", "ISO Media file produced by Google Inc.",
                "Mainconcept Video Media Handler", "SoundHandle", "Core Media Audio"]
        hv = rng.choice(pool[:4])
        ha = rng.choice(pool[4:] + ["SoundHandler"])
    return tags, hv, ha


# --------------------------------------------------------------------------- #
#  Тайминги показов
# --------------------------------------------------------------------------- #


def plan_show_times(
    rng: random.Random, duration: float, show_dur: float, want: int, guard: float,
) -> list[float]:
    """Расставляет ``want`` показов по таймлайну без наложений.

    Показы не попадают в первые и последние ``guard`` секунд. Если ролик
    короткий, число показов уменьшается автоматически.
    """
    if duration <= 0 or show_dur <= 0:
        return []
    guard = max(0.0, min(guard, duration * 0.25))
    lo = guard
    hi = duration - guard - show_dur
    if hi <= lo:
        start = max(0.0, (duration - show_dur) / 2)
        return [start] if duration >= show_dur * 0.6 else [0.0]

    span = hi - lo
    n = max(1, min(int(want), int((span + show_dur) // (show_dur * 1.12)) or 1))
    slot = (span + show_dur) / n
    starts: list[float] = []
    for i in range(n):
        room = max(0.0, slot - show_dur)
        s = lo + i * slot + rng.uniform(0.0, room)
        starts.append(round(min(hi, max(lo, s)), 3))
    return starts


# --------------------------------------------------------------------------- #
#  Основной вывод плана
# --------------------------------------------------------------------------- #


def derive(cfg: AppConfig, info: VideoInfo, copy_index: int, src_name: str = "") -> CopyPlan:
    """Выводит все параметры копии из seed.

    Args:
        cfg: настройки приложения.
        info: сведения об исходном видео.
        copy_index: номер копии (0-based).
        src_name: имя исходного файла (по умолчанию берётся из ``info``).
    """
    name = src_name or Path(info.path).name
    seed = stable_seed(name, cfg.unique.seed, copy_index)
    rng = random.Random(seed)
    u = cfg.unique
    plan = CopyPlan(seed=seed, copy_index=copy_index)

    # --- визуальные микро-правки ---
    plan.tweaks = VisualTweaks(
        zoom=_pick(rng, u.zoom, 1.0),
        shift_x=_pick(rng, u.shift, 0.0),
        shift_y=_pick(rng, u.shift, 0.0),
        rotate=_pick(rng, u.rotate, 0.0),
        brightness=_pick(rng, u.brightness, 0.0),
        contrast=_pick(rng, u.contrast, 1.0),
        saturation=_pick(rng, u.saturation, 1.0),
        gamma=_pick(rng, u.gamma, 1.0),
        hue=_pick(rng, u.hue, 0.0),
        noise=int(round(_pick(rng, u.noise, 0))),
        sharpen=_pick(rng, u.sharpen, 0.0),
        hflip=bool(u.hflip),
    )
    plan.trim_start = round(_pick(rng, u.trim_start, 0.0), 3)
    plan.trim_end = round(_pick(rng, u.trim_end, 0.0), 3)
    if info.duration - plan.trim_start - plan.trim_end < 1.0:
        plan.trim_start = plan.trim_end = 0.0
    plan.crf = max(0, min(51, cfg.output.crf + int(round(_pick(rng, u.crf_jitter, 0)))))

    plan.metadata, plan.handler_video, plan.handler_audio = build_metadata(cfg, rng, name)

    # --- реклама ---
    _derive_ad(plan, cfg, info, rng)
    return plan


def _derive_ad(plan: CopyPlan, cfg: AppConfig, info: VideoInfo, rng: random.Random) -> None:
    """Выбирает шаблон, палитру, тексты, анимации и тайминги показов."""
    ad = cfg.ad
    all_tpls = tpl_mod.load_templates()
    if not all_tpls:
        LOG.error("Пак шаблонов пуст — реклама будет пропущена")
        plan.starts = []
        return

    chosen = [t for t in all_tpls if t.id in ad.template_ids] or list(all_tpls)
    tpl = rng.choice(chosen) if cfg.unique.randomize_ad else chosen[0]
    plan.template_id = tpl.id

    pal_list = tpl.palettes or [{"from": "#7C3AED", "to": "#06B6D4",
                                 "text": "#FFFFFF", "accent": "#A5F3FC"}]
    if cfg.brand.use_brand_colors:
        plan.palette = dict(pal_list[0])
        plan.palette["from"] = cfg.brand.color_from
        plan.palette["to"] = cfg.brand.color_to
    else:
        plan.palette = dict(rng.choice(pal_list))

    font_pool = [f for f in (ad.fonts or tpl.fonts) if f] or ["Inter.ttf"]
    plan.font = rng.choice(font_pool)

    plan.icon = ad.icon or tpl.icon_type
    anims = tpl.icon_anims or ["pulse"]
    plan.icon_anim = ad.icon_anim or rng.choice(anims)

    ctx = cfg.brand.placeholders()
    heads = ad.headline_override or tpl.headline or ["{brand}"]
    subs = ad.subline_override or tpl.subline or ["{domain}"]
    subs = _filter_sublines(subs, ad)
    plan.headline = tpl_mod.substitute(rng.choice(heads), ctx)
    plan.subline = rng.choice(subs)
    cta_pool = [ad.cta_override] if ad.cta_override else (tpl.cta or ["Подключить →"])
    plan.cta = tpl_mod.substitute(rng.choice(cta_pool), ctx)

    in_pool = [a for a in (ad.anim_in or tpl.anim_in) if a in ANIMS_IN] or ["slide_up"]
    out_pool = [a for a in (ad.anim_out or tpl.anim_out) if a in ANIMS_OUT] or ["reverse"]
    plan.anim_in = rng.choice(in_pool)
    plan.anim_out = rng.choice(out_pool)

    pos_pool = [p for p in ad.positions if p in AD_POSITIONS] or ["bottom"]
    plan.position = rng.choice(pos_pool)

    if ad.layout == "auto":
        plan.layout = "card" if info.is_vertical else "bar"
    else:
        plan.layout = ad.layout

    allowed = [s for s in ad.styles if s in style_mod.STYLE_IDS] or list(style_mod.STYLE_IDS)
    plan.style = rng.choice(allowed) if cfg.unique.randomize_ad else allowed[0]

    plan.radius_style = rng.choice(["pill", "pill", "soft"])
    plan.grad_angle = rng.uniform(12.0, 46.0)
    plan.shine_period = rng.uniform(2.5, 3.5)

    plan.in_dur = round(rng.uniform(ad.in_dur_min, ad.in_dur_max), 3)
    plan.out_dur = round(rng.uniform(ad.out_dur_min, ad.out_dur_max), 3)
    plan.hold = round(rng.uniform(ad.hold_min, ad.hold_max), 3)
    plan.opacity = round(rng.uniform(ad.opacity_min, ad.opacity_max), 3)

    base_h = rng.uniform(ad.height_pct_min, ad.height_pct_max)
    plan.height_pct = round(base_h * (0.62 if plan.layout == "card" else 1.0), 4)
    jitter = ad.margin_jitter
    plan.margin_pct = round(max(0.01, ad.margin_pct + rng.uniform(-jitter, jitter)), 4)
    plan.margin_x_pct = round(max(0.005, ad.margin_x_pct + rng.uniform(-jitter, jitter) / 2), 4)

    duration = max(0.1, info.duration - plan.trim_start - plan.trim_end)
    if ad.permanent:
        # блок появляется в начале и остаётся до конца: уход не нужен
        plan.out_dur = 0.0
        plan.hold = max(0.3, duration - plan.in_dur)
        plan.starts = [0.0]
    else:
        want = rng.randint(ad.shows_min, max(ad.shows_min, ad.shows_max))
        plan.starts = plan_show_times(rng, duration, plan.banner_duration(), want,
                                      ad.edge_guard)


def _filter_sublines(subs: list[str], ad) -> list[str]:
    """Оставляет варианты подписи, все плейсхолдеры которых разрешены настройками."""
    banned: set[str] = set()
    if not ad.show_promo:
        banned.add("promo")
    if not ad.show_price:
        banned.add("price")
    ok = [s for s in subs if not (tpl_mod.placeholders_of(s) & banned)]
    return ok or ["{domain}"]


def build_banner_spec(
    plan: CopyPlan, cfg: AppConfig, info: VideoInfo, qr_url: str = "",
) -> BannerSpec:
    """Собирает :class:`BannerSpec` из плана копии и настроек."""
    ad = cfg.ad
    tpl = tpl_mod.by_id(plan.template_id)
    show_flags = ad.show_flags or bool(tpl and tpl.flags and ad.show_flags)
    show_speed = ad.show_speed or bool(tpl and tpl.speed and ad.show_speed)
    fx = (tpl.effects if tpl else {})
    return BannerSpec(
        video_w=info.width, video_h=info.height,
        layout=plan.layout, style=plan.style, position=plan.position,
        height_pct=plan.height_pct, margin_pct=plan.margin_pct,
        margin_x_pct=plan.margin_x_pct,
        opacity=plan.opacity, radius_style=plan.radius_style,
        headline=plan.headline, subline=plan.subline, cta=plan.cta,
        ctx=cfg.brand.placeholders(),
        pal=plan.palette, font=plan.font, grad_angle=plan.grad_angle,
        icon=plan.icon, icon_anim=plan.icon_anim,
        show_cta=ad.show_cta, show_promo_chip=ad.show_promo,
        show_flags=show_flags, flags=list(cfg.brand.countries),
        show_speed=show_speed, qr_url=qr_url,
        fx_shine=ad.fx_shine and fx.get("shine", True),
        fx_glow=ad.fx_glow and fx.get("glow", True),
        fx_float=ad.fx_float and fx.get("float", True),
        fx_underline=ad.fx_underline and fx.get("underline", True),
        promo_pulse=ad.promo_pulse,
        anim_in=plan.anim_in, anim_out=plan.anim_out,
        in_dur=plan.in_dur, hold=plan.hold, out_dur=plan.out_dur,
        fps=ad.fps, shine_period=plan.shine_period,
    )
