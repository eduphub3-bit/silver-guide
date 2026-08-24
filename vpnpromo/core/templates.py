"""Загрузка пака рекламных шаблонов и подстановка плейсхолдеров."""

from __future__ import annotations

import functools
import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any

from .config import resource_path

LOG = logging.getLogger(__name__)

#: Регулярка плейсхолдера вида ``{domain}``.
PLACEHOLDER = re.compile(r"\{(\w+)\}")


@dataclass
class Template:
    """Рекламный шаблон из ``templates/templates.json``."""

    id: str
    name: str
    headline: list[str] = field(default_factory=list)
    subline: list[str] = field(default_factory=list)
    cta: list[str] = field(default_factory=list)
    icon: dict[str, Any] = field(default_factory=dict)
    palettes: list[dict[str, str]] = field(default_factory=list)
    fonts: list[str] = field(default_factory=list)
    anim_in: list[str] = field(default_factory=list)
    anim_out: list[str] = field(default_factory=list)
    position: list[str] = field(default_factory=list)
    effects: dict[str, bool] = field(default_factory=dict)
    #: подсказки: шаблон «любит» флаги / промокод / индикатор скорости
    flags: bool = False
    promo: bool = False
    speed: bool = False

    @property
    def icon_type(self) -> str:
        """Имя иконки шаблона."""
        return str(self.icon.get("type", "shield"))

    @property
    def icon_anims(self) -> list[str]:
        """Допустимые анимации иконки."""
        a = self.icon.get("anim")
        if isinstance(a, str):
            return [a]
        return list(a or ["pulse"])


def _as_list(v: Any) -> list[str]:
    """Приводит значение к списку строк."""
    if v is None:
        return []
    if isinstance(v, str):
        return [v]
    return [str(x) for x in v]


@functools.lru_cache(maxsize=1)
def load_templates() -> tuple[Template, ...]:
    """Читает пак шаблонов из ``templates/templates.json``."""
    path = resource_path("templates", "templates.json")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        LOG.error("Не удалось прочитать шаблоны %s: %s", path, exc)
        return ()
    out: list[Template] = []
    for item in raw:
        try:
            out.append(Template(
                id=str(item["id"]),
                name=str(item.get("name") or item["id"]),
                headline=_as_list(item.get("headline")),
                subline=_as_list(item.get("subline")),
                cta=_as_list(item.get("cta")),
                icon=dict(item.get("icon") or {}),
                palettes=[dict(p) for p in (item.get("palettes") or [])],
                fonts=_as_list(item.get("fonts")),
                anim_in=_as_list(item.get("anim_in")),
                anim_out=_as_list(item.get("anim_out")),
                position=_as_list(item.get("position")),
                effects={str(k): bool(v) for k, v in (item.get("effects") or {}).items()},
                flags=bool(item.get("flags")),
                promo=bool(item.get("promo")),
                speed=bool(item.get("speed")),
            ))
        except (KeyError, TypeError) as exc:
            LOG.warning("Шаблон пропущен из-за ошибки формата: %s", exc)
    LOG.debug("Загружено шаблонов: %d", len(out))
    return tuple(out)


def by_id(tid: str) -> Template | None:
    """Возвращает шаблон по идентификатору."""
    for t in load_templates():
        if t.id == tid:
            return t
    return None


def substitute(text: str, ctx: dict[str, str]) -> str:
    """Подставляет ``{placeholder}`` из словаря; неизвестные оставляет пустыми."""
    def repl(m: re.Match[str]) -> str:
        return str(ctx.get(m.group(1), ""))

    return re.sub(r"\s{2,}", " ", PLACEHOLDER.sub(repl, text)).strip(" ·-—")


def placeholders_of(text: str) -> set[str]:
    """Множество имён плейсхолдеров, встречающихся в строке."""
    return set(PLACEHOLDER.findall(text or ""))


def split_runs(text: str) -> list[tuple[str, str]]:
    """Разбивает строку на куски ``(тип, значение)``.

    Тип — ``"text"`` для обычного текста или имя плейсхолдера
    (``domain``, ``promo``, ...). Используется для раздельной стилизации.
    """
    out: list[tuple[str, str]] = []
    pos = 0
    for m in PLACEHOLDER.finditer(text or ""):
        if m.start() > pos:
            out.append(("text", text[pos:m.start()]))
        out.append((m.group(1), ""))
        pos = m.end()
    if pos < len(text or ""):
        out.append(("text", text[pos:]))
    return out
