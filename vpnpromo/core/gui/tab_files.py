"""Вкладка «Файлы»: очередь, drag & drop, папка и шаблон имени вывода."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal, Slot
from PySide6.QtGui import QAction, QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel,
    QMenu, QProgressBar, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
    QWidget,
)

from ..batch import collect_videos
from ..config import VIDEO_EXTS, AppConfig
from ..probe import VideoInfo
from . import widgets as W
from .worker import ProbeWorker

LOG = logging.getLogger(__name__)

COL_NAME, COL_DUR, COL_RES, COL_STATUS, COL_PROGRESS, COL_TIME = range(6)
HEADERS = ["Файл", "Длительность", "Разрешение", "Статус", "Прогресс", "Время"]


@dataclass
class FileItem:
    """Строка очереди: исходный файл и его состояние."""

    src: str
    info: VideoInfo | None = None
    status: str = "ожидание"
    error: str = ""
    elapsed: float = 0.0
    #: прогресс по каждой копии, ключ — индекс копии
    progress: dict[int, float] = field(default_factory=dict)
    copies_done: int = 0

    @property
    def name(self) -> str:
        """Имя файла без пути."""
        return Path(self.src).name

    def overall(self, copies: int) -> float:
        """Средний прогресс по всем копиям файла."""
        if copies <= 0:
            return 0.0
        total = sum(min(1.0, v) for v in self.progress.values())
        return max(0.0, min(1.0, total / copies))


def human_duration(seconds: float) -> str:
    """Форматирует секунды как ``м:сс``."""
    if seconds <= 0:
        return "—"
    m, s = divmod(int(round(seconds)), 60)
    return f"{m}:{s:02d}"


class FilesTab(QWidget):
    """Очередь файлов и параметры вывода."""

    queue_changed = Signal()
    current_changed = Signal(str, object)     # путь, VideoInfo | None
    log = Signal(str)

    def __init__(self, ffprobe: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ffprobe = ffprobe
        self.items: list[FileItem] = []
        self._probe_thread: QThread | None = None
        self._probe_worker: ProbeWorker | None = None

        self.table = QTableWidget(0, len(HEADERS))
        self.table.setHorizontalHeaderLabels(HEADERS)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)
        self.table.itemSelectionChanged.connect(self._selection)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(COL_NAME, QHeaderView.ResizeMode.Stretch)
        for c in (COL_DUR, COL_RES, COL_STATUS, COL_PROGRESS, COL_TIME):
            hh.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setColumnWidth(COL_PROGRESS, 150)

        self.setAcceptDrops(True)

        self.btn_files = QPushButton("Добавить файлы")
        self.btn_dir = QPushButton("Добавить папку")
        self.btn_del = QPushButton("Удалить выбранные")
        self.btn_clear = QPushButton("Очистить")
        self.btn_clear.setProperty("danger", True)
        self.btn_files.clicked.connect(self.add_files_dialog)
        self.btn_dir.clicked.connect(self.add_folder_dialog)
        self.btn_del.clicked.connect(self.remove_selected)
        self.btn_clear.clicked.connect(self.clear)

        top = QHBoxLayout()
        top.setSpacing(8)
        for b in (self.btn_files, self.btn_dir, self.btn_del, self.btn_clear):
            top.addWidget(b)
        top.addStretch(1)
        self.count_label = QLabel("Файлов: 0")
        self.count_label.setProperty("dim", True)
        top.addWidget(self.count_label)

        # --- параметры вывода ---
        self.out_dir = W.line_edit(placeholder="Папка для готовых роликов")
        btn_out = QPushButton("Обзор…")
        btn_out.clicked.connect(self._pick_out_dir)
        out_row = QHBoxLayout()
        out_row.addWidget(self.out_dir, 1)
        out_row.addWidget(btn_out)
        out_wrap = W.wrap(out_row)

        self.name_template = W.line_edit("{name}_vpn_{n}")
        self.no_overwrite = QCheckBox("Не перезаписывать существующие файлы")
        self.copies = W.spin(1, 20, 1, " шт.")

        form = QVBoxLayout()
        form.setSpacing(8)
        form.addWidget(W.Field("Папка вывода", out_wrap, 150))
        form.addWidget(W.Field("Шаблон имени", self.name_template, 150))
        form.addWidget(W.hint("Подстановки: {name} — имя исходника, {n} и {nn} — номер копии, "
                              "{total} — всего копий, {date} — дата."))
        form.addWidget(W.Field("Уникальных копий из файла",
                               W.row(self.copies), 150))
        form.addWidget(self.no_overwrite)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(10)
        lay.addLayout(top)
        lay.addWidget(self.table, 1)
        lay.addWidget(W.group("Вывод", form))

        for w in (self.name_template, self.out_dir):
            w.textChanged.connect(lambda _t: self.queue_changed.emit())
        self.copies.valueChanged.connect(lambda _v: self._refresh_counts())

    # ------------------------------------------------------------------ #
    #  Настройки
    # ------------------------------------------------------------------ #

    def load(self, cfg: AppConfig) -> None:
        """Показывает настройки вывода из конфига."""
        self.out_dir.setText(cfg.output.out_dir)
        self.name_template.setText(cfg.output.name_template)
        self.no_overwrite.setChecked(cfg.output.no_overwrite)
        self.copies.setValue(max(1, min(20, cfg.output.copies)))

    def apply(self, cfg: AppConfig) -> None:
        """Записывает настройки вывода в конфиг."""
        cfg.output.out_dir = self.out_dir.text().strip()
        cfg.output.name_template = self.name_template.text().strip() or "{name}_vpn_{n}"
        cfg.output.no_overwrite = self.no_overwrite.isChecked()
        cfg.output.copies = self.copies.value()

    # ------------------------------------------------------------------ #
    #  Добавление файлов
    # ------------------------------------------------------------------ #

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:      # noqa: N802 — Qt API
        """Разрешает перетаскивание файлов и папок."""
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:                # noqa: N802 — Qt API
        """Добавляет перетащенные пути в очередь."""
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            self.add_paths(paths)
            event.acceptProposedAction()

    def add_files_dialog(self) -> None:
        """Диалог выбора файлов."""
        mask = "Видео (" + " ".join(f"*{e}" for e in VIDEO_EXTS) + ");;Все файлы (*)"
        files, _ = QFileDialog.getOpenFileNames(self, "Выберите видеофайлы", "", mask)
        if files:
            self.add_paths(files)

    def add_folder_dialog(self) -> None:
        """Диалог выбора папки (файлы ищутся рекурсивно)."""
        folder = QFileDialog.getExistingDirectory(self, "Выберите папку с видео")
        if folder:
            self.add_paths([folder])

    def add_paths(self, paths: list[str]) -> None:
        """Добавляет файлы и папки в очередь и запускает ffprobe в фоне."""
        found = collect_videos(paths)
        known = {it.src for it in self.items}
        fresh = [p for p in found if p not in known]
        if not fresh:
            self.log.emit("Новых видеофайлов не найдено")
            return
        for p in fresh:
            self.items.append(FileItem(src=p, status="чтение…"))
        self._rebuild_table()
        self.log.emit(f"Добавлено файлов: {len(fresh)}")
        self._start_probe(fresh)

    def _start_probe(self, paths: list[str]) -> None:
        """Запускает разбор параметров файлов в отдельном потоке."""
        self._stop_probe()
        thread = QThread(self)
        worker = ProbeWorker(paths, self.ffprobe)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.one.connect(self._on_probed)
        worker.finished.connect(thread.quit)
        thread.finished.connect(lambda: setattr(self, "_probe_thread", None))
        self._probe_thread, self._probe_worker = thread, worker
        thread.start()

    def _stop_probe(self) -> None:
        """Останавливает предыдущий разбор, если он ещё идёт."""
        if self._probe_worker is not None:
            self._probe_worker.stop()
        if self._probe_thread is not None:
            self._probe_thread.quit()
            self._probe_thread.wait(3000)
        self._probe_thread = self._probe_worker = None

    @Slot(str, object, str)
    def _on_probed(self, src: str, info: VideoInfo | None, err: str) -> None:
        """Сохраняет результат ffprobe для файла."""
        for row, it in enumerate(self.items):
            if it.src != src:
                continue
            it.info = info
            it.status = "готов" if info else "ошибка"
            it.error = err
            self._update_row(row)
            if err:
                self.log.emit(f"{it.name}: {err}")
            break
        self.queue_changed.emit()
        if self.table.currentRow() < 0 and self.items:
            self.table.selectRow(0)

    # ------------------------------------------------------------------ #
    #  Управление очередью
    # ------------------------------------------------------------------ #

    def remove_selected(self) -> None:
        """Удаляет выбранные строки."""
        rows = sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True)
        for r in rows:
            if 0 <= r < len(self.items):
                del self.items[r]
        self._rebuild_table()
        self.queue_changed.emit()

    def clear(self) -> None:
        """Полностью очищает очередь."""
        self.items.clear()
        self._rebuild_table()
        self.queue_changed.emit()

    def ready_items(self) -> list[FileItem]:
        """Файлы, готовые к обработке (успешно прочитанные)."""
        return [it for it in self.items if it.info is not None]

    def reset_progress(self) -> None:
        """Сбрасывает статусы перед новым запуском."""
        for it in self.items:
            if it.info is not None:
                it.status = "ожидание"
                it.error = ""
                it.elapsed = 0.0
                it.progress.clear()
                it.copies_done = 0
        self._rebuild_table()

    def _menu(self, pos) -> None:
        """Контекстное меню строки очереди."""
        row = self.table.rowAt(pos.y())
        if row < 0 or row >= len(self.items):
            return
        item = self.items[row]
        menu = QMenu(self)
        act_del = QAction("Удалить из очереди", self)
        act_del.triggered.connect(self.remove_selected)
        act_open = QAction("Открыть папку файла", self)
        act_open.triggered.connect(lambda: open_in_explorer(Path(item.src).parent))
        act_retry = QAction("Повторить (сбросить статус)", self)
        act_retry.triggered.connect(lambda: self._retry(row))
        menu.addAction(act_del)
        menu.addAction(act_open)
        menu.addSeparator()
        menu.addAction(act_retry)
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def _retry(self, row: int) -> None:
        """Сбрасывает статус одной строки."""
        it = self.items[row]
        it.status = "ожидание" if it.info else "ошибка"
        it.error = ""
        it.elapsed = 0.0
        it.progress.clear()
        it.copies_done = 0
        self._update_row(row)

    def _selection(self) -> None:
        """Сообщает о смене выбранного файла (для предпросмотра)."""
        row = self.table.currentRow()
        if 0 <= row < len(self.items):
            it = self.items[row]
            self.current_changed.emit(it.src, it.info)

    def current_item(self) -> FileItem | None:
        """Выбранная строка очереди."""
        row = self.table.currentRow()
        return self.items[row] if 0 <= row < len(self.items) else None

    # ------------------------------------------------------------------ #
    #  Обновление прогресса из очереди рендера
    # ------------------------------------------------------------------ #

    def set_task_progress(self, src: str, copy_index: int, value: float) -> None:
        """Обновляет прогресс конкретной копии файла."""
        row = self._row_of(src)
        if row < 0:
            return
        it = self.items[row]
        it.progress[copy_index] = value
        if it.status not in ("ошибка",):
            it.status = "обработка"
        self._update_row(row)

    def set_task_done(self, src: str, ok: bool, error: str, elapsed: float,
                      cancelled: bool = False) -> None:
        """Отмечает завершение одной копии."""
        row = self._row_of(src)
        if row < 0:
            return
        it = self.items[row]
        it.copies_done += 1
        it.elapsed += elapsed
        if cancelled:
            if it.status != "ошибка":
                it.status = "отменено"
        elif not ok:
            it.status = "ошибка"
            it.error = error
        elif it.copies_done >= self.copies.value():
            it.status = "готово"
            it.progress = {i: 1.0 for i in range(self.copies.value())}
        self._update_row(row)

    def _row_of(self, src: str) -> int:
        """Индекс строки по пути файла."""
        for i, it in enumerate(self.items):
            if it.src == src:
                return i
        return -1

    # ------------------------------------------------------------------ #
    #  Отрисовка таблицы
    # ------------------------------------------------------------------ #

    def _rebuild_table(self) -> None:
        """Полностью перестраивает таблицу."""
        self.table.setRowCount(len(self.items))
        for row in range(len(self.items)):
            for col in range(len(HEADERS)):
                if col == COL_PROGRESS:
                    continue
                if self.table.item(row, col) is None:
                    self.table.setItem(row, col, QTableWidgetItem(""))
            if not isinstance(self.table.cellWidget(row, COL_PROGRESS), QProgressBar):
                bar = QProgressBar()
                bar.setRange(0, 100)
                bar.setTextVisible(True)
                bar.setFormat("%p%")
                self.table.setCellWidget(row, COL_PROGRESS, bar)
            self._update_row(row)
        self._refresh_counts()

    def _update_row(self, row: int) -> None:
        """Обновляет содержимое одной строки."""
        if not (0 <= row < len(self.items)):
            return
        it = self.items[row]
        info = it.info
        cells = {
            COL_NAME: it.name,
            COL_DUR: human_duration(info.duration) if info else "—",
            COL_RES: info.describe() if info else "—",
            COL_STATUS: it.error or it.status,
            COL_TIME: f"{it.elapsed:.1f} с" if it.elapsed else "—",
        }
        for col, text in cells.items():
            cell = self.table.item(row, col)
            if cell is None:
                cell = QTableWidgetItem()
                self.table.setItem(row, col, cell)
            cell.setText(text)
            if col == COL_NAME:
                cell.setToolTip(it.src)
            if col == COL_STATUS and it.error:
                cell.setToolTip(it.error)
        bar = self.table.cellWidget(row, COL_PROGRESS)
        if isinstance(bar, QProgressBar):
            bar.setValue(int(it.overall(self.copies.value()) * 100))
        self._refresh_counts()

    def _refresh_counts(self) -> None:
        """Обновляет подпись со счётчиком файлов."""
        ready = len(self.ready_items())
        total_out = ready * self.copies.value()
        self.count_label.setText(f"Файлов: {len(self.items)} · к обработке: {ready} "
                                 f"· копий на выходе: {total_out}")

    def _pick_out_dir(self) -> None:
        """Диалог выбора папки вывода."""
        folder = QFileDialog.getExistingDirectory(self, "Папка для готовых роликов",
                                                  self.out_dir.text())
        if folder:
            self.out_dir.setText(folder)


def open_in_explorer(path: Path) -> None:
    """Открывает каталог в файловом менеджере системы."""
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(path))                       # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except OSError as exc:
        LOG.warning("Не удалось открыть %s: %s", path, exc)
