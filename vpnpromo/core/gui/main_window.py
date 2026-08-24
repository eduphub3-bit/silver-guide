"""Главное окно приложения: вкладки, очередь, пресеты, панель лога."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QTimer, Signal, Slot
from PySide6.QtGui import QAction, QCloseEvent
from PySide6.QtWidgets import (
    QHBoxLayout, QInputDialog, QLabel, QMainWindow, QMessageBox, QPlainTextEdit,
    QProgressBar, QPushButton, QSplitter, QTabWidget, QVBoxLayout, QWidget,
)

from ..batch import BatchRunner, Task
from ..config import AppConfig, presets_dir, settings_path
from ..logs import log_dir
from ..probe import ProbeError, find_binary
from ..renderer import RenderResult
from .tab_ad import AdTab
from .tab_files import FilesTab, open_in_explorer
from .tab_output import OutputTab
from .tab_unique import UniqueTab
from .tab_watermark import WatermarkTab
from .worker import BatchWorker

LOG = logging.getLogger(__name__)

#: Задержка перед перестройкой предпросмотра после правки настроек, мс.
PREVIEW_DEBOUNCE = 260


class GuiLogHandler(logging.Handler):
    """Передаёт записи логгера в панель лога через сигнал Qt."""

    def __init__(self, emitter: "LogEmitter") -> None:
        super().__init__()
        self.emitter = emitter

    def emit(self, record: logging.LogRecord) -> None:
        """Отправляет отформатированную запись в интерфейс."""
        try:
            self.emitter.message.emit(self.format(record))
        except RuntimeError:
            pass


class LogEmitter(QWidget):
    """Носитель сигнала для потокобезопасной передачи строк лога."""

    message = Signal(str)


class MainWindow(QMainWindow):
    """Окно VPN Promo Studio."""

    def __init__(self, cfg: AppConfig, ffmpeg: str, ffprobe: str) -> None:
        super().__init__()
        self.cfg = cfg
        self.ffmpeg = ffmpeg
        self.ffprobe = ffprobe
        self.runner: BatchRunner | None = None
        self.worker: BatchWorker | None = None
        self.thread: QThread | None = None

        self.setWindowTitle("VPN Promo Studio")
        self.resize(1180, 780)
        self.setMinimumSize(980, 640)

        self.tabs = QTabWidget()
        self.tab_files = FilesTab(ffprobe)
        self.tab_ad = AdTab(ffmpeg)
        self.tab_wm = WatermarkTab(ffmpeg)
        self.tab_unique = UniqueTab()
        self.tab_output = OutputTab()
        self.tabs.addTab(self.tab_files, "Файлы")
        self.tabs.addTab(self.tab_ad, "Реклама")
        self.tabs.addTab(self.tab_wm, "Вотермарк")
        self.tabs.addTab(self.tab_unique, "Уникализация")
        self.tabs.addTab(self.tab_output, "Вывод")

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(4000)
        self.log_view.setPlaceholderText("Здесь появятся сообщения обработки и команды ffmpeg")

        self.splitter = QSplitter(Qt.Orientation.Vertical)
        self.splitter.addWidget(self.tabs)
        self.splitter.addWidget(self.log_view)
        self.splitter.setStretchFactor(0, 5)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([640, 120])

        central = QWidget()
        lay = QVBoxLayout(central)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(8)
        lay.addWidget(self.splitter, 1)
        lay.addWidget(self._bottom_bar())
        self.setCentralWidget(central)

        self._build_menu()
        self._wire()

        self._emitter = LogEmitter(self)
        self._emitter.message.connect(self.append_log)
        handler = GuiLogHandler(self._emitter)
        handler.setLevel(logging.INFO)
        handler.setFormatter(logging.Formatter("%(asctime)s  %(message)s", "%H:%M:%S"))
        logging.getLogger().addHandler(handler)
        self._log_handler = handler

        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(PREVIEW_DEBOUNCE)
        self._preview_timer.timeout.connect(self._refresh_previews)

        self.load_config(cfg)
        self.tab_output.check_ffmpeg()

    # ------------------------------------------------------------------ #
    #  Разметка
    # ------------------------------------------------------------------ #

    def _bottom_bar(self) -> QWidget:
        """Нижняя панель: общий прогресс и кнопки управления."""
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress_label = QLabel("Обработано 0 из 0")
        self.progress_label.setMinimumWidth(180)

        self.btn_start = QPushButton("Старт")
        self.btn_start.setProperty("accent", True)
        self.btn_pause = QPushButton("Пауза")
        self.btn_stop = QPushButton("Стоп")
        self.btn_stop.setProperty("danger", True)
        self.btn_log = QPushButton("Скрыть лог")
        self.btn_pause.setEnabled(False)
        self.btn_stop.setEnabled(False)

        self.btn_start.clicked.connect(self.start)
        self.btn_pause.clicked.connect(self.toggle_pause)
        self.btn_stop.clicked.connect(self.stop)
        self.btn_log.clicked.connect(self.toggle_log)

        row = QHBoxLayout()
        row.setContentsMargins(4, 0, 4, 0)
        row.setSpacing(10)
        row.addWidget(self.progress, 1)
        row.addWidget(self.progress_label)
        row.addWidget(self.btn_start)
        row.addWidget(self.btn_pause)
        row.addWidget(self.btn_stop)
        row.addWidget(self.btn_log)
        bar = QWidget()
        bar.setLayout(row)
        return bar

    def _build_menu(self) -> None:
        """Строит главное меню."""
        m_file = self.menuBar().addMenu("Файл")
        act_add = QAction("Добавить файлы…", self)
        act_add.triggered.connect(self.tab_files.add_files_dialog)
        act_dir = QAction("Добавить папку…", self)
        act_dir.triggered.connect(self.tab_files.add_folder_dialog)
        act_out = QAction("Открыть папку вывода", self)
        act_out.triggered.connect(lambda: open_in_explorer(Path(self.cfg.output.out_dir)))
        act_quit = QAction("Выход", self)
        act_quit.triggered.connect(self.close)
        for a in (act_add, act_dir, act_out):
            m_file.addAction(a)
        m_file.addSeparator()
        m_file.addAction(act_quit)

        self.m_presets = self.menuBar().addMenu("Пресеты")
        self._rebuild_presets_menu()

        m_help = self.menuBar().addMenu("Справка")
        act_log = QAction("Открыть папку логов", self)
        act_log.triggered.connect(lambda: open_in_explorer(log_dir()))
        act_about = QAction("О программе", self)
        act_about.triggered.connect(self._about)
        m_help.addAction(act_log)
        m_help.addAction(act_about)

    def _wire(self) -> None:
        """Связывает сигналы вкладок."""
        self.tab_files.current_changed.connect(self._on_current_file)
        self.tab_files.queue_changed.connect(self._on_settings_changed)
        self.tab_files.log.connect(self.append_log)
        for tab in (self.tab_ad, self.tab_wm, self.tab_unique, self.tab_output):
            tab.changed.connect(self._on_settings_changed)
        self.tab_ad.preview.error.connect(self.append_log)
        self.tab_wm.preview.error.connect(self.append_log)

    # ------------------------------------------------------------------ #
    #  Конфиг
    # ------------------------------------------------------------------ #

    def load_config(self, cfg: AppConfig) -> None:
        """Раздаёт конфиг вкладкам."""
        self.cfg = cfg
        for tab in (self.tab_files, self.tab_ad, self.tab_wm, self.tab_unique, self.tab_output):
            tab.load(cfg)
        self._refresh_previews()

    def collect_config(self) -> AppConfig:
        """Собирает актуальный конфиг из всех вкладок."""
        cfg = self.cfg
        for tab in (self.tab_files, self.tab_ad, self.tab_wm, self.tab_unique, self.tab_output):
            tab.apply(cfg)
        cfg.validate()
        return cfg

    @Slot()
    def _on_settings_changed(self) -> None:
        """Откладывает пересборку предпросмотра, пока пользователь крутит слайдеры."""
        self._preview_timer.start()

    def _refresh_previews(self) -> None:
        """Пересобирает предпросмотр обеих вкладок из актуальных настроек."""
        cfg = self.collect_config()
        self.tab_ad.preview.set_config(cfg)
        self.tab_wm.preview.set_config(cfg)

    @Slot(str, object)
    def _on_current_file(self, path: str, info) -> None:
        """Передаёт выбранный файл в предпросмотры."""
        self.tab_ad.set_source(path, info)
        self.tab_wm.set_source(path, info)

    # ------------------------------------------------------------------ #
    #  Пресеты
    # ------------------------------------------------------------------ #

    def _rebuild_presets_menu(self) -> None:
        """Пересобирает меню пресетов."""
        self.m_presets.clear()
        act_save = QAction("Сохранить как…", self)
        act_save.triggered.connect(self._preset_save)
        self.m_presets.addAction(act_save)
        act_folder = QAction("Открыть папку пресетов", self)
        act_folder.triggered.connect(lambda: open_in_explorer(presets_dir()))
        self.m_presets.addAction(act_folder)
        self.m_presets.addSeparator()

        files = sorted(presets_dir().glob("*.json"))
        if not files:
            empty = QAction("(пресетов нет)", self)
            empty.setEnabled(False)
            self.m_presets.addAction(empty)
            return
        for f in files:
            sub = self.m_presets.addMenu(f.stem)
            a_load = QAction("Загрузить", self)
            a_load.triggered.connect(lambda _c=False, p=f: self._preset_load(p))
            a_ren = QAction("Переименовать…", self)
            a_ren.triggered.connect(lambda _c=False, p=f: self._preset_rename(p))
            a_del = QAction("Удалить", self)
            a_del.triggered.connect(lambda _c=False, p=f: self._preset_delete(p))
            for a in (a_load, a_ren, a_del):
                sub.addAction(a)

    def _preset_save(self) -> None:
        """Сохраняет текущие настройки как именованный пресет."""
        name, ok = QInputDialog.getText(self, "Сохранить пресет", "Название:")
        if not ok or not name.strip():
            return
        safe = "".join(c for c in name.strip() if c not in '\\/:*?"<>|')
        path = presets_dir() / f"{safe}.json"
        try:
            self.collect_config().save(path)
        except OSError as exc:
            QMessageBox.warning(self, "Не удалось сохранить", str(exc))
            return
        self.append_log(f"Пресет сохранён: {path.name}")
        self._rebuild_presets_menu()

    def _preset_load(self, path: Path) -> None:
        """Загружает пресет."""
        try:
            cfg = AppConfig.load(path)
        except (OSError, json.JSONDecodeError) as exc:
            QMessageBox.warning(self, "Не удалось загрузить", str(exc))
            return
        self.load_config(cfg)
        self.append_log(f"Пресет загружен: {path.name}")

    def _preset_rename(self, path: Path) -> None:
        """Переименовывает пресет."""
        name, ok = QInputDialog.getText(self, "Переименовать пресет", "Новое название:",
                                        text=path.stem)
        if not ok or not name.strip():
            return
        safe = "".join(c for c in name.strip() if c not in '\\/:*?"<>|')
        try:
            path.rename(path.with_name(f"{safe}.json"))
        except OSError as exc:
            QMessageBox.warning(self, "Не удалось переименовать", str(exc))
            return
        self._rebuild_presets_menu()

    def _preset_delete(self, path: Path) -> None:
        """Удаляет пресет после подтверждения."""
        if QMessageBox.question(self, "Удалить пресет", f"Удалить «{path.stem}»?") \
                != QMessageBox.StandardButton.Yes:
            return
        try:
            path.unlink()
        except OSError as exc:
            QMessageBox.warning(self, "Не удалось удалить", str(exc))
            return
        self._rebuild_presets_menu()

    # ------------------------------------------------------------------ #
    #  Запуск очереди
    # ------------------------------------------------------------------ #

    def _validate(self, cfg: AppConfig) -> str:
        """Проверяет готовность к запуску. Возвращает текст ошибки или пустую строку."""
        if not self.tab_files.ready_items():
            return "Очередь пуста: добавьте хотя бы один видеофайл."
        try:
            find_binary("ffmpeg", cfg.output.ffmpeg_path)
            find_binary("ffprobe", cfg.output.ffprobe_path)
        except ProbeError as exc:
            return str(exc)
        out = Path(cfg.output.out_dir or "").expanduser()
        if not str(out):
            return "Не выбрана папка вывода."
        try:
            out.mkdir(parents=True, exist_ok=True)
            probe_file = out / ".vpnpromo_write_test"
            probe_file.write_text("", encoding="utf-8")
            probe_file.unlink()
        except OSError as exc:
            return f"Папка вывода недоступна для записи: {exc}"
        return ""

    def start(self) -> None:
        """Запускает обработку очереди."""
        if self.thread is not None:
            return
        cfg = self.collect_config()
        problem = self._validate(cfg)
        if problem:
            QMessageBox.warning(self, "Нельзя запустить", problem)
            return
        try:
            self.ffmpeg = find_binary("ffmpeg", cfg.output.ffmpeg_path)
            self.ffprobe = find_binary("ffprobe", cfg.output.ffprobe_path)
        except ProbeError as exc:
            QMessageBox.warning(self, "ffmpeg не найден", str(exc))
            return

        self.tab_files.reset_progress()
        items = self.tab_files.ready_items()
        infos = {it.src: it.info for it in items if it.info is not None}
        runner = BatchRunner(cfg, self.ffmpeg, self.ffprobe)
        tasks = runner.build_tasks(list(infos), infos)
        if not tasks:
            QMessageBox.warning(self, "Нечего обрабатывать", "Не удалось построить задачи.")
            return

        self.runner = runner
        self.worker = BatchWorker(runner, tasks)
        self.thread = QThread(self)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.task_started.connect(self._on_task_started)
        self.worker.task_progress.connect(self._on_task_progress)
        self.worker.task_done.connect(self._on_task_done)
        self.worker.overall.connect(self._on_overall)
        self.worker.log.connect(self.append_log)
        self.worker.finished.connect(self._on_finished)
        self.thread.start()

        self.progress.setValue(0)
        self.progress_label.setText(f"Обработано 0 из {len(tasks)}")
        self._set_running(True)

    def toggle_pause(self) -> None:
        """Ставит очередь на паузу или снимает с неё."""
        if self.runner is None:
            return
        if self.runner.paused:
            self.runner.resume()
            self.btn_pause.setText("Пауза")
            self.append_log("Обработка возобновлена")
        else:
            self.runner.pause()
            self.btn_pause.setText("Продолжить")
            self.append_log("Пауза: текущие задачи будут дорабатывать")

    def stop(self) -> None:
        """Немедленно останавливает очередь."""
        if self.runner is None:
            return
        self.append_log("Останавливаю обработку…")
        self.btn_stop.setEnabled(False)
        self.runner.stop()

    def _set_running(self, running: bool) -> None:
        """Переключает доступность кнопок."""
        self.btn_start.setEnabled(not running)
        self.btn_pause.setEnabled(running)
        self.btn_stop.setEnabled(running)
        self.btn_pause.setText("Пауза")
        self.tabs.setTabEnabled(0, True)

    # ------------------------------------------------------------------ #

    @Slot(object)
    def _on_task_started(self, task: Task) -> None:
        """Отмечает начало обработки копии."""
        self.tab_files.set_task_progress(task.src, task.copy_index, 0.0)

    @Slot(object, float)
    def _on_task_progress(self, task: Task, value: float) -> None:
        """Обновляет прогресс копии."""
        self.tab_files.set_task_progress(task.src, task.copy_index, value)

    @Slot(object, object)
    def _on_task_done(self, task: Task, res: RenderResult) -> None:
        """Обрабатывает завершение копии."""
        self.tab_files.set_task_done(task.src, res.ok, res.error, res.elapsed, res.cancelled)
        name = Path(task.src).name
        if res.ok:
            self.append_log(f"Готово: {name} → {Path(res.dst).name} ({res.elapsed:.1f} с)")
        elif res.cancelled:
            self.append_log(f"Отменено: {name}")
        else:
            self.append_log(f"Ошибка: {name} — {res.error}")

    @Slot(int, int)
    def _on_overall(self, done: int, total: int) -> None:
        """Обновляет общий прогресс."""
        self.progress.setValue(int(done * 100 / max(1, total)))
        self.progress_label.setText(f"Обработано {done} из {total}")

    @Slot(object)
    def _on_finished(self, results: list) -> None:
        """Завершает работу очереди и освобождает поток."""
        if self.thread is not None:
            self.thread.quit()
            self.thread.wait(5000)
        self.thread = None
        self.worker = None
        good = sum(1 for r in results if getattr(r, "ok", False))
        self.progress.setValue(100 if results and good == len(results) else self.progress.value())
        self._set_running(False)
        if self.runner is not None and self.runner.cancelled:
            self.append_log(f"Обработка остановлена пользователем: готово {good} из "
                            f"{len(results)}")
        else:
            self.append_log(f"Очередь завершена: {good} из {len(results)}")
        self.runner = None

    # ------------------------------------------------------------------ #

    @Slot(str)
    def append_log(self, text: str) -> None:
        """Добавляет строку в панель лога, схлопывая повторы подряд."""
        body = text.split("  ", 1)[-1]
        if body == getattr(self, "_last_log", None):
            self._log_repeats = getattr(self, "_log_repeats", 1) + 1
            cursor_text = f"{text}  (×{self._log_repeats})"
            doc = self.log_view.document()
            block = doc.lastBlock()
            cur = self.log_view.textCursor()
            cur.setPosition(block.position())
            cur.movePosition(cur.MoveOperation.EndOfBlock, cur.MoveMode.KeepAnchor)
            cur.insertText(cursor_text)
            return
        self._last_log = body
        self._log_repeats = 1
        self.log_view.appendPlainText(text)

    def toggle_log(self) -> None:
        """Показывает или прячет панель лога."""
        sizes = self.splitter.sizes()
        if sizes[1] > 0:
            self._log_size = sizes[1]
            self.splitter.setSizes([sum(sizes), 0])
            self.btn_log.setText("Показать лог")
        else:
            keep = getattr(self, "_log_size", 140)
            self.splitter.setSizes([max(200, sum(sizes) - keep), keep])
            self.btn_log.setText("Скрыть лог")

    def _about(self) -> None:
        """Окно «О программе»."""
        QMessageBox.information(
            self, "VPN Promo Studio",
            "VPN Promo Studio\n\n"
            "Пакетное наложение анимированной VPN-рекламы, вотермарка и уникализация видео.\n"
            f"Логи: {log_dir()}\nПресеты: {presets_dir()}",
        )

    # ------------------------------------------------------------------ #

    def closeEvent(self, event: QCloseEvent) -> None:                # noqa: N802 — Qt API
        """Останавливает обработку и сохраняет настройки при выходе."""
        if self.thread is not None:
            answer = QMessageBox.question(
                self, "Обработка идёт", "Прервать обработку и выйти?")
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            if self.runner is not None:
                self.runner.stop()
            self.thread.quit()
            self.thread.wait(8000)
            self.thread = None
        try:
            self.collect_config().save(settings_path())
        except OSError as exc:
            LOG.warning("Не удалось сохранить настройки: %s", exc)
        logging.getLogger().removeHandler(self._log_handler)
        self.tab_ad.preview.shutdown()
        self.tab_wm.preview.shutdown()
        self.tab_files._stop_probe()
        super().closeEvent(event)
