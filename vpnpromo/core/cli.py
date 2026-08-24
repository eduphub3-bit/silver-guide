"""Командный интерфейс для отладки пайплайна без GUI.

Примеры:

    python -m vpnpromo.core.cli render video.mp4 -o out/ --copies 3
    python -m vpnpromo.core.cli probe video.mp4
    python -m vpnpromo.core.cli preview video.mp4 --frames 10
    python -m vpnpromo.core.cli templates
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from pathlib import Path

if __package__ in (None, ""):                       # запуск файлом, а не модулем
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from vpnpromo.core import logs, templates as tpl_mod
from vpnpromo.core.banner import Banner
from vpnpromo.core.batch import BatchCallbacks, BatchRunner, collect_videos
from vpnpromo.core.config import (
    AppConfig, default_config, default_output_dir, resource_path, settings_path)
from vpnpromo.core.probe import ProbeError, find_binary, probe
from vpnpromo.core.qr import build_url
from vpnpromo.core.unique import build_banner_spec, derive

LOG = logging.getLogger("cli")


def load_config(path: str | None) -> AppConfig:
    """Загружает конфиг: ``--config`` → автосохранение GUI → пресет по умолчанию."""
    if path:
        cfg = AppConfig.load(path)
    else:
        p = settings_path()
        if p.exists():
            cfg = AppConfig.load(p)
        else:
            bundled = resource_path("presets", "default.json")
            cfg = AppConfig.load(bundled) if bundled.is_file() else default_config()
    if not cfg.output.out_dir.strip():
        cfg.output.out_dir = default_output_dir()
    return cfg


def _binaries(cfg: AppConfig) -> tuple[str, str]:
    """Пути к ffmpeg и ffprobe с учётом настроек."""
    return (find_binary("ffmpeg", cfg.output.ffmpeg_path),
            find_binary("ffprobe", cfg.output.ffprobe_path))


# --------------------------------------------------------------------------- #
#  Команды
# --------------------------------------------------------------------------- #


def cmd_probe(args: argparse.Namespace) -> int:
    """Печатает параметры файлов."""
    cfg = load_config(args.config)
    _, ffprobe = _binaries(cfg)
    for src in collect_videos(args.inputs):
        try:
            info = probe(src, ffprobe)
        except ProbeError as exc:
            print(f"{src}: ОШИБКА {exc}")
            continue
        print(f"{src}\n  {info.width}x{info.height} @ {info.fps:.3f} fps, "
              f"{info.duration:.2f} с, rotate={info.rotate}, "
              f"аудио={'есть' if info.has_audio else 'нет'} ({info.acodec}), "
              f"видео={info.vcodec}")
    return 0


def cmd_templates(args: argparse.Namespace) -> int:
    """Показывает список шаблонов."""
    for t in tpl_mod.load_templates():
        print(f"{t.id:12} {t.name:12} иконка={t.icon_type:13} палитр={len(t.palettes)} "
              f"заголовков={len(t.headline)}")
    return 0


def cmd_plan(args: argparse.Namespace) -> int:
    """Печатает план уникализации для файла, не запуская рендер."""
    cfg = load_config(args.config)
    _, ffprobe = _binaries(cfg)
    for src in collect_videos(args.inputs):
        info = probe(src, ffprobe)
        for i in range(args.copies):
            plan = derive(cfg, info, i, Path(src).name)
            print(f"--- {Path(src).name} копия {i + 1} seed={plan.seed}")
            print(f"    {plan.summary()}")
            print(f"    фильтры: {plan.tweaks.summary()}")
            print(f"    trim={plan.trim_start:.3f}/{plan.trim_end:.3f} crf={plan.crf}")
            print(f"    метаданные: {json.dumps(plan.metadata, ensure_ascii=False)}")
    return 0


def cmd_preview(args: argparse.Namespace) -> int:
    """Сохраняет PNG-кадры анимации баннера — быстрый визуальный контроль."""
    cfg = load_config(args.config)
    _, ffprobe = _binaries(cfg)
    src = collect_videos(args.inputs)[0]
    info = probe(src, ffprobe)
    plan = derive(cfg, info, args.copy, Path(src).name)
    url = build_url(cfg.brand.link, Path(src).stem, cfg.ad.qr_utm) if cfg.ad.show_qr else ""
    banner = Banner(build_banner_spec(plan, cfg, info, url))
    out = Path(args.out or "preview")
    out.mkdir(parents=True, exist_ok=True)
    n = max(2, args.frames)
    dur = banner.spec.duration
    for i in range(n):
        t = dur * i / (n - 1)
        banner.frame(t).save(out / f"frame_{i:02d}_{t:.2f}s.png")
    print(f"Сохранено {n} кадров в {out} (лента {banner.band_w}x{banner.band_h} "
          f"в точке {banner.band_x},{banner.band_y})")
    return 0


def cmd_render(args: argparse.Namespace) -> int:
    """Обрабатывает файлы пакетом."""
    cfg = load_config(args.config)
    if args.out:
        cfg.output.out_dir = args.out
    if args.copies:
        cfg.output.copies = args.copies
    if args.workers:
        cfg.output.workers = args.workers
    if args.seed is not None:
        cfg.unique.seed = args.seed
    if args.preset:
        cfg.output.preset = args.preset
    if args.crf is not None:
        cfg.output.crf = args.crf
    cfg.validate()

    ffmpeg, ffprobe = _binaries(cfg)
    sources = collect_videos(args.inputs)
    if not sources:
        print("Не найдено ни одного видеофайла", file=sys.stderr)
        return 2

    def on_done(task, res) -> None:
        mark = "ОК " if res.ok else "СБОЙ"
        print(f"[{mark}] {Path(task.src).name} → {Path(res.dst).name} "
              f"({res.elapsed:.1f} с)" + (f"  {res.error}" if res.error else ""))

    runner = BatchRunner(cfg, ffmpeg, ffprobe,
                         BatchCallbacks(on_task_done=on_done, on_log=print))
    infos, errors = runner.probe_all(sources)
    for src, err in errors:
        print(f"[СБОЙ] {Path(src).name}: {err}")
    tasks = runner.build_tasks([s for s in sources if s in infos], infos)
    t0 = time.monotonic()
    results = runner.run(tasks)
    good = sum(1 for r in results if r.ok)
    print(f"Итого: {good}/{len(results)} за {time.monotonic() - t0:.1f} с")
    return 0 if good == len(results) and not errors else 1


# --------------------------------------------------------------------------- #


def build_parser() -> argparse.ArgumentParser:
    """Собирает разбор аргументов командной строки."""
    ap = argparse.ArgumentParser(
        prog="vpnpromo", description="VPN Promo Studio — консольный интерфейс")
    ap.add_argument("-c", "--config", default=None, help="путь к JSON-конфигу")
    ap.add_argument("-v", "--verbose", action="store_true", help="подробный лог")

    # те же флаги принимаются и после имени команды: SUPPRESS не даёт
    # подкоманде затереть значение, заданное до неё
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("-c", "--config", default=argparse.SUPPRESS,
                        help="путь к JSON-конфигу")
    common.add_argument("-v", "--verbose", action="store_true",
                        default=argparse.SUPPRESS, help="подробный лог")

    sub = ap.add_subparsers(dest="command", required=True, parser_class=(
        lambda **kw: argparse.ArgumentParser(parents=[common], **kw)))

    p = sub.add_parser("probe", help="показать параметры файлов")
    p.add_argument("inputs", nargs="+")
    p.set_defaults(func=cmd_probe)

    p = sub.add_parser("templates", help="список шаблонов")
    p.set_defaults(func=cmd_templates)

    p = sub.add_parser("plan", help="показать план уникализации")
    p.add_argument("inputs", nargs="+")
    p.add_argument("--copies", type=int, default=3)
    p.set_defaults(func=cmd_plan)

    p = sub.add_parser("preview", help="сохранить кадры анимации баннера")
    p.add_argument("inputs", nargs="+")
    p.add_argument("-o", "--out", help="каталог для кадров")
    p.add_argument("--frames", type=int, default=10)
    p.add_argument("--copy", type=int, default=0)
    p.set_defaults(func=cmd_preview)

    p = sub.add_parser("render", help="обработать файлы")
    p.add_argument("inputs", nargs="+")
    p.add_argument("-o", "--out", help="каталог вывода")
    p.add_argument("--copies", type=int, help="копий из каждого файла")
    p.add_argument("--workers", type=int, help="параллельных задач")
    p.add_argument("--seed", type=int, help="глобальный seed")
    p.add_argument("--preset", help="preset x264")
    p.add_argument("--crf", type=int)
    p.set_defaults(func=cmd_render)
    return ap


def main(argv: list[str] | None = None) -> int:
    """Точка входа CLI."""
    args = build_parser().parse_args(argv)
    logs.setup(logging.DEBUG if args.verbose else logging.WARNING)
    try:
        return int(args.func(args))
    except ProbeError as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("Прервано", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
