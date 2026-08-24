"""Вкладка «Вывод»: кодирование, аппаратное ускорение, потоки, пути."""

from __future__ import annotations

import os

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox, QFileDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget,
)

from ..config import FFMPEG_PRESETS, AppConfig
from ..probe import ProbeError, available_encoders, ffmpeg_version, find_binary
from . import widgets as W

#: Аппаратные кодировщики и их человекочитаемые названия.
HW_LABELS = {
    "auto": "Автоматически",
    "h264_nvenc": "NVIDIA NVENC",
    "h264_qsv": "Intel Quick Sync",
    "h264_videotoolbox": "Apple VideoToolbox",
    "h264_amf": "AMD AMF",
}


class OutputTab(QWidget):
    """Параметры кодирования и окружения."""

    changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._loading = False

        self.crf = W.spin(14, 32, 21)
        self.preset = W.combo([(p, p) for p in FFMPEG_PRESETS], "veryfast")
        self.container = W.combo([("mp4", "MP4"), ("mov", "MOV"), ("mkv", "MKV")], "mp4")
        self.audio_bitrate = W.combo([(b, b) for b in ("128k", "160k", "192k", "256k")], "160k")

        self.hwaccel = QCheckBox("Аппаратное ускорение (при ошибке — откат на libx264)")
        self.hw_encoder = W.combo(list(HW_LABELS.items()), "auto")
        self.workers = W.spin(1, 8, max(1, (os.cpu_count() or 4) // 2), " шт.")
        self.write_csv = QCheckBox("Сохранять CSV-отчёт в папку вывода")

        self.ffmpeg_path = W.line_edit(placeholder="Пусто — искать в ./bin и PATH")
        btn_ffmpeg = QPushButton("Обзор…")
        btn_ffmpeg.clicked.connect(self._pick_ffmpeg)
        path_row = QHBoxLayout()
        path_row.addWidget(self.ffmpeg_path, 1)
        path_row.addWidget(btn_ffmpeg)
        wrap = W.wrap(path_row)

        self.status = QLabel("—")
        self.status.setWordWrap(True)
        self.status.setProperty("dim", True)
        btn_check = QPushButton("Проверить ffmpeg")
        btn_check.clicked.connect(self.check_ffmpeg)

        enc = QVBoxLayout()
        enc.setSpacing(6)
        enc.addWidget(W.Field("CRF (меньше — качественнее)", W.row(self.crf), 220))
        enc.addWidget(W.Field("Preset x264", W.row(self.preset), 220))
        enc.addWidget(W.Field("Контейнер", W.row(self.container), 220))
        enc.addWidget(W.Field("Битрейт аудио (при перекодировании)",
                              W.row(self.audio_bitrate), 220))
        enc.addWidget(self.hwaccel)
        enc.addWidget(W.Field("Кодировщик", W.row(self.hw_encoder), 220))
        enc.addWidget(W.hint("У аппаратных кодировщиков нет CRF: значение пересчитывается "
                             "в их шкалу качества."))

        run = QVBoxLayout()
        run.setSpacing(6)
        run.addWidget(W.Field("Параллельных задач", W.row(self.workers), 220))
        run.addWidget(self.write_csv)

        env = QVBoxLayout()
        env.setSpacing(6)
        env.addWidget(W.Field("Путь к ffmpeg", wrap, 220))
        env.addWidget(W.row(btn_check))
        env.addWidget(self.status)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(12)
        lay.addWidget(W.group("Кодирование", enc))
        lay.addWidget(W.group("Обработка", run))
        lay.addWidget(W.group("Окружение", env))
        lay.addStretch(1)

        for w in (self.crf, self.workers):
            w.valueChanged.connect(lambda _v: self._emit())
        for c in (self.preset, self.container, self.audio_bitrate, self.hw_encoder):
            c.currentIndexChanged.connect(lambda _i: self._emit())
        for cb in (self.hwaccel, self.write_csv):
            cb.toggled.connect(self._emit)
        self.ffmpeg_path.textChanged.connect(lambda _t: self._emit())
        self.hwaccel.toggled.connect(self.hw_encoder.setEnabled)

    # ------------------------------------------------------------------ #

    def _emit(self) -> None:
        """Сообщает об изменении настроек."""
        if not self._loading:
            self.changed.emit()

    def _pick_ffmpeg(self) -> None:
        """Диалог выбора исполняемого файла ffmpeg."""
        path, _ = QFileDialog.getOpenFileName(self, "Выберите ffmpeg", "",
                                              "Исполняемые файлы (*);;Все файлы (*)")
        if path:
            self.ffmpeg_path.setText(path)
            self.check_ffmpeg()

    def check_ffmpeg(self) -> None:
        """Проверяет доступность ffmpeg и показывает найденные кодировщики."""
        try:
            path = find_binary("ffmpeg", self.ffmpeg_path.text().strip())
            version = ffmpeg_version(path)
            enc = available_encoders(path)
            hw = sorted(n for n in HW_LABELS if n != "auto" and n in enc)
            hw_text = ", ".join(HW_LABELS[n] for n in hw) or "не найдено"
            self.status.setText(f"{path}\n{version}\nАппаратные кодировщики: {hw_text}")
        except ProbeError as exc:
            self.status.setText(f"Ошибка: {exc}")

    # ------------------------------------------------------------------ #

    def load(self, cfg: AppConfig) -> None:
        """Показывает настройки вывода."""
        self._loading = True
        o = cfg.output
        self.crf.setValue(o.crf)
        W.set_combo(self.preset, o.preset)
        W.set_combo(self.container, o.container)
        W.set_combo(self.audio_bitrate, o.audio_bitrate)
        self.hwaccel.setChecked(o.hwaccel)
        W.set_combo(self.hw_encoder, o.hwaccel_encoder)
        self.hw_encoder.setEnabled(o.hwaccel)
        self.workers.setValue(o.workers)
        self.write_csv.setChecked(o.write_csv)
        self.ffmpeg_path.setText(o.ffmpeg_path)
        self._loading = False

    def apply(self, cfg: AppConfig) -> None:
        """Переносит значения виджетов в конфиг."""
        o = cfg.output
        o.crf = self.crf.value()
        o.preset = W.combo_value(self.preset)
        o.container = W.combo_value(self.container)
        o.audio_bitrate = W.combo_value(self.audio_bitrate)
        o.hwaccel = self.hwaccel.isChecked()
        o.hwaccel_encoder = W.combo_value(self.hw_encoder)
        o.workers = self.workers.value()
        o.write_csv = self.write_csv.isChecked()
        o.ffmpeg_path = self.ffmpeg_path.text().strip()
