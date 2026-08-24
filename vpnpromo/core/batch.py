"""Очередь файлов, пул воркеров и CSV-отчёт."""

from __future__ import annotations

import csv
import logging
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable, Sequence

from .config import VIDEO_EXTS, AppConfig
from .probe import ProbeError, VideoInfo, probe
from .renderer import RenderResult, Renderer

LOG = logging.getLogger(__name__)


# --------------------------------------------------------------------------- #
#  Поиск файлов
# --------------------------------------------------------------------------- #


def collect_videos(paths: Iterable[str], recursive: bool = True) -> list[str]:
    """Собирает список видеофайлов из путей (файлы и каталоги).

    Дубликаты убираются, порядок сохраняется.
    """
    out: list[str] = []
    seen: set[str] = set()

    def add(p: Path) -> None:
        rp = str(p.resolve())
        if rp not in seen and p.suffix.lower() in VIDEO_EXTS:
            seen.add(rp)
            out.append(str(p))

    for raw in paths:
        p = Path(raw).expanduser()
        if p.is_dir():
            it = p.rglob("*") if recursive else p.glob("*")
            for f in sorted(it):
                if f.is_file():
                    add(f)
        elif p.is_file():
            add(p)
    return out


# --------------------------------------------------------------------------- #
#  Задачи
# --------------------------------------------------------------------------- #


@dataclass
class Task:
    """Одна выходная копия одного исходного файла."""

    src: str
    dst: str
    copy_index: int
    info: VideoInfo | None = None
    #: порядковый номер в общей очереди (для UI)
    order: int = 0


@dataclass
class BatchCallbacks:
    """Колбэки прогресса. Вызываются из рабочих потоков."""

    on_task_start: Callable[[Task], None] | None = None
    on_task_progress: Callable[[Task, float], None] | None = None
    on_task_done: Callable[[Task, RenderResult], None] | None = None
    on_overall: Callable[[int, int], None] | None = None
    on_log: Callable[[str], None] | None = None


def output_name(template: str, src: Path, copy_index: int, total: int, ext: str) -> str:
    """Формирует имя выходного файла по шаблону.

    Поддерживаемые подстановки: ``{name}``, ``{n}``, ``{nn}``, ``{total}``,
    ``{date}``, ``{ext}``.
    """
    fields = {
        "name": src.stem,
        "n": copy_index + 1,
        "nn": f"{copy_index + 1:02d}",
        "total": total,
        "date": datetime.now().strftime("%Y%m%d"),
        "ext": ext.lstrip("."),
    }
    try:
        base = template.format(**fields)
    except (KeyError, IndexError, ValueError) as exc:
        LOG.warning("Некорректный шаблон имени %r (%s), используется {name}_vpn_{n}",
                    template, exc)
        base = f"{fields['name']}_vpn_{fields['n']}"
    base = "".join(c for c in base if c not in '\\/:*?"<>|').strip() or "output"
    return base + ("" if base.lower().endswith(ext.lower()) else ext)


def unique_path(path: Path) -> Path:
    """Подбирает свободное имя, дописывая ``_1``, ``_2`` и т. д."""
    if not path.exists():
        return path
    for i in range(1, 10000):
        cand = path.with_name(f"{path.stem}_{i}{path.suffix}")
        if not cand.exists():
            return cand
    return path.with_name(f"{path.stem}_{int(time.time())}{path.suffix}")


# --------------------------------------------------------------------------- #
#  Запуск очереди
# --------------------------------------------------------------------------- #


class BatchRunner:
    """Обрабатывает очередь файлов пулом потоков.

    Ошибка одного файла не останавливает очередь: результат помечается неудачным,
    текст ошибки попадает в отчёт и лог.
    """

    def __init__(
        self,
        cfg: AppConfig,
        ffmpeg: str,
        ffprobe: str,
        callbacks: BatchCallbacks | None = None,
    ) -> None:
        self.cfg = cfg
        self.ffmpeg = ffmpeg
        self.ffprobe = ffprobe
        self.cb = callbacks or BatchCallbacks()

        self._cancel = threading.Event()
        self._resume = threading.Event()
        self._resume.set()
        self._lock = threading.Lock()
        self._renderers: set[Renderer] = set()
        self._done = 0
        self._total = 0
        self.results: list[RenderResult] = []

    # ------------------------------------------------------------------ #

    def pause(self) -> None:
        """Приостанавливает выдачу новых задач (текущие дорабатывают)."""
        self._resume.clear()

    def resume(self) -> None:
        """Возобновляет работу после паузы."""
        self._resume.set()

    @property
    def paused(self) -> bool:
        """True, если очередь на паузе."""
        return not self._resume.is_set()

    def stop(self) -> None:
        """Останавливает очередь и прерывает текущие вызовы ffmpeg."""
        self._cancel.set()
        self._resume.set()
        with self._lock:
            renderers = list(self._renderers)
        for r in renderers:
            r.stop()

    @property
    def cancelled(self) -> bool:
        """True, если была команда «Стоп»."""
        return self._cancel.is_set()

    # ------------------------------------------------------------------ #

    def build_tasks(self, sources: Sequence[str], infos: dict[str, VideoInfo] | None = None) -> list[Task]:
        """Разворачивает список исходников в список задач (с учётом числа копий)."""
        out = self.cfg.output
        out_dir = Path(out.out_dir).expanduser()
        out_dir.mkdir(parents=True, exist_ok=True)
        ext = "." + (out.container or "mp4").lstrip(".")
        tasks: list[Task] = []
        order = 0
        for src in sources:
            p = Path(src)
            for i in range(max(1, out.copies)):
                name = output_name(out.name_template, p, i, out.copies, ext)
                dst = out_dir / name
                if out.no_overwrite:
                    dst = unique_path(dst)
                tasks.append(Task(src=src, dst=str(dst), copy_index=i,
                                  info=(infos or {}).get(src), order=order))
                order += 1
        return tasks

    def probe_all(self, sources: Sequence[str]) -> tuple[dict[str, VideoInfo], list[tuple[str, str]]]:
        """Читает параметры всех файлов. Возвращает (сведения, ошибки)."""
        infos: dict[str, VideoInfo] = {}
        errors: list[tuple[str, str]] = []
        for src in sources:
            if self._cancel.is_set():
                break
            try:
                infos[src] = probe(src, self.ffprobe)
            except ProbeError as exc:
                errors.append((src, str(exc)))
                self._log(f"Пропущен {Path(src).name}: {exc}")
        return infos, errors

    # ------------------------------------------------------------------ #

    def run(self, tasks: Sequence[Task]) -> list[RenderResult]:
        """Выполняет задачи пулом воркеров и возвращает результаты."""
        self.results = []
        self._done = 0
        self._total = len(tasks)
        if not tasks:
            return []

        workers = max(1, min(8, int(self.cfg.output.workers)))
        self._log(f"Старт: задач {self._total}, потоков {workers}")
        started = time.monotonic()

        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="vpnpromo") as pool:
            futures: list[Future[RenderResult]] = [pool.submit(self._run_one, t) for t in tasks]
            for f in futures:
                try:
                    res = f.result()
                except Exception as exc:                       # noqa: BLE001 — воркер не должен ронять очередь
                    LOG.exception("Непредвиденная ошибка воркера")
                    res = RenderResult(src="", dst="", ok=False, error=str(exc))
                self.results.append(res)

        elapsed = time.monotonic() - started
        good = sum(1 for r in self.results if r.ok)
        self._log(f"Готово: {good} из {self._total} за {elapsed:.1f} с")

        if self.cfg.output.write_csv and self.results:
            try:
                path = write_report(self.results, Path(self.cfg.output.out_dir))
                self._log(f"Отчёт: {path}")
            except OSError as exc:
                LOG.warning("Не удалось записать CSV-отчёт: %s", exc)
        return self.results

    # ------------------------------------------------------------------ #

    def _run_one(self, task: Task) -> RenderResult:
        """Обрабатывает одну задачу в рабочем потоке."""
        self._resume.wait()
        if self._cancel.is_set():
            return RenderResult(src=task.src, dst=task.dst, ok=False,
                                error="Отменено", cancelled=True)

        renderer = Renderer(self.cfg, self.ffmpeg, self.ffprobe, self._cancel)
        with self._lock:
            self._renderers.add(renderer)
        if self.cb.on_task_start:
            self.cb.on_task_start(task)
        try:
            cb = None
            if self.cb.on_task_progress:
                cb = lambda p, t=task: self.cb.on_task_progress(t, p)   # noqa: E731
            res = renderer.render(task.src, task.dst, task.copy_index, task.info, cb)
        finally:
            with self._lock:
                self._renderers.discard(renderer)
                self._done += 1
                done, total = self._done, self._total
        if self.cb.on_task_done:
            self.cb.on_task_done(task, res)
        if self.cb.on_overall:
            self.cb.on_overall(done, total)
        return res

    def _log(self, message: str) -> None:
        """Пишет сообщение в лог и в GUI-панель."""
        LOG.info(message)
        if self.cb.on_log:
            self.cb.on_log(message)


# --------------------------------------------------------------------------- #
#  CSV-отчёт
# --------------------------------------------------------------------------- #

CSV_COLUMNS = [
    "время", "исходный файл", "выходной файл", "копия", "seed", "статус", "ошибка",
    "длительность обработки, с", "разрешение", "длительность видео, с",
    "шаблон", "стиль", "палитра", "шрифт", "иконка", "анимация иконки", "макет", "позиция",
    "анимация входа", "анимация выхода", "показов", "моменты показа", "hold, с",
    "высота блока, %", "прозрачность блока", "заголовок", "подпись", "CTA",
    "вотермарк: угол", "вотермарк: прозрачность",
    "визуальные фильтры", "обрезка начала, с", "обрезка конца, с", "CRF",
    "метаданные",
]


def write_report(results: Sequence[RenderResult], out_dir: Path) -> Path:
    """Пишет CSV-отчёт по результатам пакета.

    Возвращает путь к созданному файлу. Разделитель — ``;`` и BOM, чтобы файл
    корректно открывался в Excel с кириллицей.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"vpnpromo_report_{datetime.now():%Y%m%d_%H%M%S}.csv"
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(CSV_COLUMNS)
        for r in results:
            p = r.plan
            info = r.info
            w.writerow([
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                r.src, r.dst,
                (p.copy_index + 1) if p else "",
                p.seed if p else "",
                "ок" if r.ok else ("отменено" if r.cancelled else "ошибка"),
                r.error,
                f"{r.elapsed:.2f}",
                f"{info.width}x{info.height}" if info else "",
                f"{info.duration:.2f}" if info else "",
                p.template_id if p else "",
                p.style if p else "",
                f"{p.palette.get('from','')}→{p.palette.get('to','')}" if p else "",
                p.font if p else "",
                p.icon if p else "",
                p.icon_anim if p else "",
                p.layout if p else "",
                p.position if p else "",
                p.anim_in if p else "",
                p.anim_out if p else "",
                len(p.starts) if p else 0,
                ", ".join(f"{s:.2f}" for s in p.starts) if p else "",
                f"{p.hold:.2f}" if p else "",
                f"{p.height_pct * 100:.2f}" if p else "",
                f"{p.opacity:.2f}" if p else "",
                p.headline if p else "",
                p.subline if p else "",
                p.cta if p else "",
                r.watermark_corner,
                f"{r.watermark_opacity:.2f}" if r.watermark_opacity else "",
                p.tweaks.summary() if p else "",
                f"{p.trim_start:.3f}" if p else "",
                f"{p.trim_end:.3f}" if p else "",
                p.crf if p else "",
                "; ".join(f"{k}={v}" for k, v in p.metadata.items()) if p else "",
            ])
    LOG.info("CSV-отчёт сохранён: %s", path)
    return path
