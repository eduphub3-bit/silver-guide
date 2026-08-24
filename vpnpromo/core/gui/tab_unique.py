"""Вкладка «Уникализация»: визуальные микро-правки, метаданные, seed."""

from __future__ import annotations

import random

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QHBoxLayout, QHeaderView, QPushButton,
    QScrollArea, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from ..config import AppConfig, DEFAULT_DEVICES
from . import widgets as W

#: Колонки таблицы устройств.
DEVICE_COLUMNS = [
    ("platform", "Платформа"),
    ("make", "Производитель (make)"),
    ("model", "Модель"),
    ("manufacturer", "Вендор"),
    ("os", "Версия ОС"),
    ("software", "Прошивка / ПО"),
]


class UniqueTab(QWidget):
    """Диапазоны уникализации и наборы метаданных."""

    changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._loading = False

        self.rows: dict[str, W.RangeRow] = {}
        visual = QVBoxLayout()
        visual.setSpacing(1)
        for key, title, lo, hi, step, dec, tip in (
            ("zoom", "Зум / кроп", 1.0, 1.20, 0.001, 3,
             "Небольшое увеличение кадра с обрезкой краёв"),
            ("shift", "Сдвиг кадра", -0.05, 0.05, 0.001, 3,
             "Смещение области кадрирования в долях стороны"),
            ("rotate", "Микро-поворот, °", -3.0, 3.0, 0.01, 2,
             "Поворот с автоматическим увеличением, чтобы не оголить углы"),
            ("brightness", "Яркость", -0.2, 0.2, 0.001, 3, "eq=brightness"),
            ("contrast", "Контраст", 0.8, 1.2, 0.001, 3, "eq=contrast"),
            ("saturation", "Насыщенность", 0.8, 1.2, 0.001, 3, "eq=saturation"),
            ("gamma", "Гамма", 0.8, 1.2, 0.001, 3, "eq=gamma"),
            ("hue", "Оттенок, °", -15.0, 15.0, 0.1, 1, "hue=h"),
            ("noise", "Зерно", 0.0, 30.0, 1.0, 0, "noise=alls"),
            ("sharpen", "Резкость", 0.0, 1.5, 0.01, 2, "unsharp"),
            ("trim_start", "Обрезка начала, с", 0.0, 3.0, 0.01, 2, "-ss"),
            ("trim_end", "Обрезка конца, с", 0.0, 3.0, 0.01, 2, "-t"),
            ("crf_jitter", "Разброс CRF", -6.0, 6.0, 1.0, 0,
             "Прибавка к базовому CRF со вкладки «Вывод»"),
        ):
            row = W.RangeRow(title, lo, hi, step, dec, tip)
            row.changed.connect(self._emit)
            self.rows[key] = row
            visual.addWidget(row)

        self.hflip = QCheckBox("Зеркалить по горизонтали (меняет кадр заметно)")
        self.randomize_ad = QCheckBox("Случайные шаблон, палитра, шрифт и анимация для каждой копии")
        visual.addWidget(self.hflip)
        visual.addWidget(self.randomize_ad)
        visual.addWidget(W.hint("Значения выводятся из seed: один и тот же seed даёт "
                                "побайтно одинаковый результат."))

        # --- seed ---
        self.seed = W.spin(0, 2_000_000_000, 0, width=160)
        btn_seed = QPushButton("Случайный seed")
        btn_seed.clicked.connect(self._random_seed)
        seed_wrap = W.row(self.seed, btn_seed)

        seed_lay = QVBoxLayout()
        seed_lay.addWidget(W.Field("Глобальный seed", seed_wrap, 190))
        seed_lay.addWidget(W.hint("Seed копии = хеш(имя файла + глобальный seed + номер копии)."))

        # --- метаданные ---
        self.meta_enabled = QCheckBox("Подменять метаданные")
        self.strip_source = QCheckBox("Полностью удалять метаданные исходника (-map_metadata -1)")
        self.write_device = QCheckBox("Писать теги устройства (make/model/com.android.*/Apple)")
        self.write_datetime = QCheckBox("Писать случайную дату съёмки")
        self.shuffle_tags = QCheckBox("Случайный набор и порядок тегов")
        self.randomize_handler = QCheckBox("Случайные handler_name дорожек")
        self.strip_encoder = QCheckBox("Убирать тег encoder=LavfXX (-fflags +bitexact)")
        self.date_from = W.line_edit("2024-01-01")
        self.date_to = W.line_edit("2025-12-31")

        self.write_location = QCheckBox("Писать координаты съёмки")
        self.lat = W.FloatSlider(-90.0, 90.0, 0.0001, 4)
        self.lon = W.FloatSlider(-180.0, 180.0, 0.0001, 4)
        self.radius = W.FloatSlider(0.1, 500.0, 0.1, 1, " км")

        self.titles = W.LinesEdit("Основы имён: video, clip, IMG…", 3)
        self.artists = W.LinesEdit("Значения тега artist (можно пусто)", 3)
        self.comments = W.LinesEdit("Значения тега comment", 3)

        meta = QVBoxLayout()
        meta.setSpacing(4)
        for cb in (self.meta_enabled, self.strip_source, self.write_device,
                   self.write_datetime, self.shuffle_tags, self.randomize_handler,
                   self.strip_encoder):
            meta.addWidget(cb)
        meta.addWidget(W.Field("Дата съёмки с", self.date_from, 190))
        meta.addWidget(W.Field("Дата съёмки по", self.date_to, 190))
        meta.addWidget(self.write_location)
        meta.addWidget(W.Field("Широта", self.lat, 190))
        meta.addWidget(W.Field("Долгота", self.lon, 190))
        meta.addWidget(W.Field("Радиус разброса", self.radius, 190))
        meta.addWidget(W.hint("Координаты пишутся тегом location в формате ISO 6709."))
        meta.addWidget(W.hint("Основы имён файла (title)"))
        meta.addWidget(self.titles)
        meta.addWidget(W.hint("Значения artist"))
        meta.addWidget(self.artists)
        meta.addWidget(W.hint("Значения comment"))
        meta.addWidget(self.comments)

        # --- таблица устройств ---
        self.devices = QTableWidget(0, len(DEVICE_COLUMNS))
        self.devices.setHorizontalHeaderLabels([c[1] for c in DEVICE_COLUMNS])
        self.devices.verticalHeader().setVisible(False)
        self.devices.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.devices.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.devices.setFixedHeight(200)
        self.devices.itemChanged.connect(lambda _i: self._emit())

        btn_add = QPushButton("Добавить устройство")
        btn_del = QPushButton("Удалить выбранное")
        btn_reset = QPushButton("Вернуть стандартный список")
        btn_add.clicked.connect(self._add_device)
        btn_del.clicked.connect(self._del_device)
        btn_reset.clicked.connect(self._reset_devices)
        dev_btns = QHBoxLayout()
        for b in (btn_add, btn_del, btn_reset):
            dev_btns.addWidget(b)
        dev_btns.addStretch(1)

        dev = QVBoxLayout()
        dev.addWidget(self.devices)
        dev.addLayout(dev_btns)
        dev.addWidget(W.hint("Платформа: apple — пишутся теги com.apple.quicktime.*, "
                             "любое другое значение — com.android.*."))

        inner = QWidget()
        il = QVBoxLayout(inner)
        il.setContentsMargins(12, 12, 12, 12)
        il.setSpacing(12)
        il.addWidget(W.group("Визуальные микро-правки", visual))
        il.addWidget(W.group("Seed", seed_lay))
        il.addWidget(W.group("Метаданные", meta))
        il.addWidget(W.group("Пресеты устройств", dev))
        il.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidget(inner)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(scroll)

        for cb in (self.hflip, self.randomize_ad, self.meta_enabled, self.strip_source,
                   self.write_device, self.write_datetime, self.shuffle_tags,
                   self.randomize_handler, self.strip_encoder, self.write_location):
            cb.toggled.connect(self._emit)
        for le in (self.date_from, self.date_to):
            le.textChanged.connect(lambda _t: self._emit())
        for sl in (self.lat, self.lon, self.radius):
            sl.changed.connect(lambda _v: self._emit())
        for te in (self.titles, self.artists, self.comments):
            te.changed.connect(self._emit)
        self.seed.valueChanged.connect(lambda _v: self._emit())

    # ------------------------------------------------------------------ #

    def _emit(self) -> None:
        """Сообщает об изменении настроек."""
        if not self._loading:
            self.changed.emit()

    def _random_seed(self) -> None:
        """Ставит случайный глобальный seed."""
        self.seed.setValue(random.randrange(1, 2_000_000_000))

    def _add_device(self) -> None:
        """Добавляет пустую строку устройства."""
        self._append_device({"platform": "android", "make": "", "model": "",
                             "manufacturer": "", "os": "", "software": ""})
        self._emit()

    def _del_device(self) -> None:
        """Удаляет выбранные строки устройств."""
        rows = sorted({i.row() for i in self.devices.selectedIndexes()}, reverse=True)
        for r in rows:
            self.devices.removeRow(r)
        self._emit()

    def _reset_devices(self) -> None:
        """Восстанавливает стандартный список устройств."""
        self._fill_devices([dict(d) for d in DEFAULT_DEVICES])
        self._emit()

    def _append_device(self, dev: dict[str, str]) -> None:
        """Добавляет строку в таблицу устройств."""
        row = self.devices.rowCount()
        self.devices.insertRow(row)
        for col, (key, _label) in enumerate(DEVICE_COLUMNS):
            self.devices.setItem(row, col, QTableWidgetItem(str(dev.get(key, ""))))

    def _fill_devices(self, devices: list[dict[str, str]]) -> None:
        """Заполняет таблицу устройств."""
        self.devices.blockSignals(True)
        self.devices.setRowCount(0)
        for d in devices:
            self._append_device(d)
        self.devices.blockSignals(False)

    def _devices_value(self) -> list[dict[str, str]]:
        """Считывает таблицу устройств."""
        out: list[dict[str, str]] = []
        for row in range(self.devices.rowCount()):
            dev: dict[str, str] = {}
            for col, (key, _label) in enumerate(DEVICE_COLUMNS):
                item = self.devices.item(row, col)
                dev[key] = item.text().strip() if item else ""
            if dev.get("model") or dev.get("make"):
                out.append(dev)
        return out or [dict(d) for d in DEFAULT_DEVICES]

    # ------------------------------------------------------------------ #

    def load(self, cfg: AppConfig) -> None:
        """Показывает настройки уникализации."""
        self._loading = True
        u = cfg.unique
        for key, row in self.rows.items():
            row.load(getattr(u, key))
        self.hflip.setChecked(u.hflip)
        self.randomize_ad.setChecked(u.randomize_ad)
        self.seed.setValue(int(u.seed))

        m = u.meta
        self.meta_enabled.setChecked(m.enabled)
        self.strip_source.setChecked(m.strip_source)
        self.write_device.setChecked(m.write_device)
        self.write_datetime.setChecked(m.write_datetime)
        self.shuffle_tags.setChecked(m.shuffle_tags)
        self.randomize_handler.setChecked(m.randomize_handler)
        self.strip_encoder.setChecked(m.strip_encoder)
        self.date_from.setText(m.date_from)
        self.date_to.setText(m.date_to)
        self.write_location.setChecked(m.write_location)
        self.lat.set_value(m.lat)
        self.lon.set_value(m.lon)
        self.radius.set_value(m.radius_km)
        self.titles.set_lines(m.titles)
        self.artists.set_lines(m.artists)
        self.comments.set_lines(m.comments)
        self._fill_devices(m.devices or [dict(d) for d in DEFAULT_DEVICES])
        self._loading = False

    def apply(self, cfg: AppConfig) -> None:
        """Переносит значения виджетов в конфиг."""
        u = cfg.unique
        for key, row in self.rows.items():
            setattr(u, key, row.value())
        u.hflip = self.hflip.isChecked()
        u.randomize_ad = self.randomize_ad.isChecked()
        u.seed = int(self.seed.value())

        m = u.meta
        m.enabled = self.meta_enabled.isChecked()
        m.strip_source = self.strip_source.isChecked()
        m.write_device = self.write_device.isChecked()
        m.write_datetime = self.write_datetime.isChecked()
        m.shuffle_tags = self.shuffle_tags.isChecked()
        m.randomize_handler = self.randomize_handler.isChecked()
        m.strip_encoder = self.strip_encoder.isChecked()
        m.date_from = self.date_from.text().strip()
        m.date_to = self.date_to.text().strip()
        m.write_location = self.write_location.isChecked()
        m.lat = self.lat.value()
        m.lon = self.lon.value()
        m.radius_km = self.radius.value()
        m.titles = self.titles.lines() or ["video"]
        m.artists = self.artists.lines()
        m.comments = self.comments.lines()
        m.devices = self._devices_value()
