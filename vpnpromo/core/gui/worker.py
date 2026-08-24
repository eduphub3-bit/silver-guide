"""Обёртки фоновых задач для Qt: очередь рендера, ffprobe, снятие кадра.

Вся тяжёлая работа выполняется в :class:`QThread`, интерфейс получает
результаты сигналами. Бизнес-логика живёт в ``core`` — здесь только мост.
"""

from __future__ import annotations

import logging
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Sequence

from PySide6.QtCore import QObject, Signal, Slot
from PySide6.QtGui import QImage

from ..batch import BatchCallbacks, BatchRunner, Task
from ..probe import NO_WINDOW, ProbeError, VideoInfo, probe
from ..renderer import RenderResult

LOG = logging.getLogger(__name__)


class BatchWorker(QObject):
    """Выполняет очередь задач и транслирует прогресс сигналами Qt."""

    task_started = Signal(object)          # Task
    task_progress = Signal(object, float)  # Task, 0..1
    task_done = Signal(object, object)     # Task, RenderResult
    overall = Signal(int, int)             # сделано, всего
    log = Signal(str)
    finished = Signal(object)              # list[RenderResult]

    def __init__(self, runner: BatchRunner, tasks: Sequence[Task]) -> None:
        super().__init__()
        self.runner = runner
        self.tasks = list(tasks)
        runner.cb = BatchCallbacks(
            on_task_start=self.task_started.emit,
            on_task_progress=self.task_progress.emit,
            on_task_done=self.task_done.emit,
            on_overall=self.overall.emit,
            on_log=self.log.emit,
        )

    @Slot()
    def run(self) -> None:
        """Запускает очередь (вызывается в рабочем потоке)."""
        results: list[RenderResult] = []
        try:
            results = self.runner.run(self.tasks)
        except Exception as exc:                    # noqa: BLE001 — поток не должен падать молча
            LOG.exception("Сбой очереди")
            self.log.emit(f"Сбой очереди: {exc}")
        finally:
            self.finished.emit(results)


class ProbeWorker(QObject):
    """Читает параметры файлов через ffprobe в фоне."""

    one = Signal(str, object, str)   # путь, VideoInfo | None, текст ошибки
    finished = Signal()

    def __init__(self, paths: Sequence[str], ffprobe: str) -> None:
        super().__init__()
        self.paths = list(paths)
        self.ffprobe = ffprobe
        self._stop = False

    def stop(self) -> None:
        """Просит прервать разбор очереди."""
        self._stop = True

    @Slot()
    def run(self) -> None:
        """Последовательно разбирает файлы."""
        for p in self.paths:
            if self._stop:
                break
            try:
                info: VideoInfo | None = probe(p, self.ffprobe)
                err = ""
            except ProbeError as exc:
                info, err = None, str(exc)
            self.one.emit(p, info, err)
        self.finished.emit()


class FrameWorker(QObject):
    """Достаёт кадр из видео и отдаёт его как :class:`QImage`."""

    ready = Signal(str, object)      # путь к видео, QImage
    failed = Signal(str)

    def __init__(self, ffmpeg: str) -> None:
        super().__init__()
        self.ffmpeg = ffmpeg

    @Slot(str, float, int)
    def grab(self, src: str, at: float, max_width: int = 1280) -> None:
        """Снимает кадр в момент ``at`` и масштабирует до ``max_width``."""
        tmp = ""
        try:
            fd, tmp = tempfile.mkstemp(suffix=".png", prefix="vpnpromo_frame_")
            os.close(fd)
            cmd = [
                self.ffmpeg, "-hide_banner", "-nostdin", "-y", "-loglevel", "error",
                "-ss", f"{max(0.0, at):.3f}", "-i", src, "-frames:v", "1",
                "-vf", f"scale='min({max_width},iw)':-2:flags=bicubic",
                "-f", "image2", tmp,
            ]
            res = subprocess.run(cmd, capture_output=True, timeout=60,
                                 creationflags=NO_WINDOW)
            if res.returncode != 0 or not Path(tmp).is_file() or Path(tmp).stat().st_size == 0:
                msg = res.stderr.decode("utf-8", "replace").strip()[:200]
                self.failed.emit(msg or "Не удалось получить кадр")
                return
            img = QImage(tmp)
            if img.isNull():
                self.failed.emit("Кадр не читается")
                return
            self.ready.emit(src, img.copy())
        except (OSError, subprocess.SubprocessError) as exc:
            self.failed.emit(str(exc))
        finally:
            if tmp:
                try:
                    Path(tmp).unlink(missing_ok=True)
                except OSError:
                    pass
