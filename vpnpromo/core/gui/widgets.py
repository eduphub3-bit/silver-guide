"""Переиспользуемые виджеты интерфейса.

Виджеты не содержат бизнес-логики: они только показывают значения и сообщают
об изменениях сигналом :attr:`changed`.
"""

from __future__ import annotations

from typing import Iterable, Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QColorDialog, QComboBox, QDoubleSpinBox, QFrame, QGridLayout,
    QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QPlainTextEdit, QPushButton, QSizePolicy, QSlider, QSpinBox, QVBoxLayout,
    QWidget,
)

from ..config import Range


def wrap(layout, spacing: int = 8) -> QWidget:
    """Оборачивает раскладку в прозрачный контейнер."""
    widget = QWidget()
    widget.setProperty("transparent", True)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(spacing)
    widget.setLayout(layout)
    return widget


def row(*items: QWidget, stretch: bool = True, spacing: int = 8) -> QWidget:
    """Горизонтальный ряд виджетов в прозрачном контейнере."""
    lay = QHBoxLayout()
    for it in items:
        lay.addWidget(it)
    if stretch:
        lay.addStretch(1)
    return wrap(lay, spacing)


def hline() -> QFrame:
    """Горизонтальный разделитель."""
    f = QFrame()
    f.setProperty("line", True)
    f.setFixedHeight(1)
    return f


def hint(text: str) -> QLabel:
    """Подпись-подсказка мелким серым шрифтом."""
    lb = QLabel(text)
    lb.setProperty("hint", True)
    lb.setWordWrap(True)
    return lb


def group(title: str, layout) -> QGroupBox:
    """Групповая рамка с заданной раскладкой."""
    box = QGroupBox(title)
    box.setLayout(layout)
    return box


class FloatSlider(QWidget):
    """Слайдер вещественного значения со спинбоксом."""

    changed = Signal(float)

    def __init__(self, lo: float, hi: float, step: float = 0.01, decimals: int = 3,
                 suffix: str = "", parent: QWidget | None = None,
                 compact: bool = False) -> None:
        super().__init__(parent)
        self.setProperty("transparent", True)
        self._lo, self._hi, self._step = lo, hi, step
        self._scale = int(round(1.0 / step))
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(int(lo * self._scale), int(hi * self._scale))
        self.spin = QDoubleSpinBox()
        self.spin.setDecimals(decimals)
        self.spin.setRange(lo, hi)
        self.spin.setSingleStep(step)
        self.spin.setSuffix(suffix)
        self.spin.setFixedWidth(96)
        if compact:
            self.spin.setProperty("compact", True)
            self.spin.setFixedHeight(24)
            self.setFixedHeight(28)

        lay.addWidget(self.slider, 1)
        lay.addWidget(self.spin)

        self.slider.valueChanged.connect(self._from_slider)
        self.spin.valueChanged.connect(self._from_spin)
        self._guard = False

    def _from_slider(self, v: int) -> None:
        if self._guard:
            return
        self._guard = True
        self.spin.setValue(v / self._scale)
        self._guard = False
        self.changed.emit(self.value())

    def _from_spin(self, v: float) -> None:
        if self._guard:
            return
        self._guard = True
        self.slider.setValue(int(round(v * self._scale)))
        self._guard = False
        self.changed.emit(self.value())

    def value(self) -> float:
        """Текущее значение."""
        return float(self.spin.value())

    def set_value(self, v: float) -> None:
        """Устанавливает значение без лишних сигналов."""
        self._guard = True
        self.spin.setValue(max(self._lo, min(self._hi, float(v))))
        self.slider.setValue(int(round(self.spin.value() * self._scale)))
        self._guard = False


class RangeRow(QWidget):
    """Строка «чекбокс + два слайдера min/max» для :class:`Range`."""

    changed = Signal()

    def __init__(self, title: str, lo: float, hi: float, step: float = 0.001,
                 decimals: int = 3, tip: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("transparent", True)
        lay = QGridLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setHorizontalSpacing(8)
        lay.setVerticalSpacing(0)

        self.check = QCheckBox(title)
        self.check.setMinimumWidth(150)
        if tip:
            self.check.setToolTip(tip)
        self.min = FloatSlider(lo, hi, step, decimals, compact=True)
        self.max = FloatSlider(lo, hi, step, decimals, compact=True)

        lay.addWidget(self.check, 0, 0, 2, 1)
        lay.addWidget(QLabel("от"), 0, 1)
        lay.addWidget(self.min, 0, 2)
        lay.addWidget(QLabel("до"), 1, 1)
        lay.addWidget(self.max, 1, 2)
        lay.setColumnStretch(2, 1)

        self.check.toggled.connect(self._toggle)
        self.min.changed.connect(self._on_min)
        self.max.changed.connect(self._on_max)

    def _toggle(self, on: bool) -> None:
        self.min.setEnabled(on)
        self.max.setEnabled(on)
        self.changed.emit()

    def _on_min(self, v: float) -> None:
        if v > self.max.value():
            self.max.set_value(v)
        self.changed.emit()

    def _on_max(self, v: float) -> None:
        if v < self.min.value():
            self.min.set_value(v)
        self.changed.emit()

    def load(self, r: Range) -> None:
        """Показывает значения диапазона."""
        self.check.setChecked(bool(r.enabled))
        self.min.set_value(r.min)
        self.max.set_value(r.max)
        self.min.setEnabled(r.enabled)
        self.max.setEnabled(r.enabled)

    def value(self) -> Range:
        """Собирает :class:`Range` из полей."""
        return Range(self.check.isChecked(), self.min.value(), self.max.value())


class ColorButton(QPushButton):
    """Кнопка выбора цвета с квадратиком-образцом."""

    color_changed = Signal(str)

    def __init__(self, color: str = "#FFFFFF", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._color = color
        self.setFixedWidth(112)
        self.clicked.connect(self._pick)
        self._refresh()

    def _refresh(self) -> None:
        pix = QPixmap(16, 16)
        pix.fill(QColor(self._color))
        self.setIcon(QIcon(pix))
        self.setText(self._color.upper())

    def _pick(self) -> None:
        col = QColorDialog.getColor(QColor(self._color), self, "Выбор цвета")
        if col.isValid():
            self.set_color(col.name())
            self.color_changed.emit(self._color)

    def color(self) -> str:
        """Текущий цвет в формате ``#RRGGBB``."""
        return self._color

    def set_color(self, value: str) -> None:
        """Устанавливает цвет без сигнала."""
        self._color = (value or "#FFFFFF").upper()
        self._refresh()


class CheckList(QListWidget):
    """Список с галочками для мультивыбора."""

    changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self.itemChanged.connect(lambda _i: self.changed.emit())

    def fill(self, options: Sequence[tuple[str, str]], checked: Iterable[str]) -> None:
        """Заполняет список парами ``(значение, подпись)``."""
        checked_set = set(checked)
        self.blockSignals(True)
        self.clear()
        for value, label in options:
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, value)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if value in checked_set
                               else Qt.CheckState.Unchecked)
            self.addItem(item)
        self.blockSignals(False)

    def checked(self) -> list[str]:
        """Список отмеченных значений."""
        out = []
        for i in range(self.count()):
            item = self.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                out.append(str(item.data(Qt.ItemDataRole.UserRole)))
        return out


class LinesEdit(QPlainTextEdit):
    """Многострочный редактор списка строк (одна строка — один элемент)."""

    changed = Signal()

    def __init__(self, placeholder: str = "", rows: int = 4,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setPlaceholderText(placeholder)
        self.setFixedHeight(22 * rows)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.textChanged.connect(self.changed.emit)

    def set_lines(self, lines: Iterable[str]) -> None:
        """Показывает список строк."""
        self.blockSignals(True)
        self.setPlainText("\n".join(lines))
        self.blockSignals(False)

    def lines(self) -> list[str]:
        """Непустые строки редактора."""
        return [s.strip() for s in self.toPlainText().splitlines() if s.strip()]


class Field(QWidget):
    """Подписанное поле: заголовок слева, виджет справа."""

    def __init__(self, label: str, widget: QWidget, width: int = 150,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("transparent", True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        lb = QLabel(label)
        lb.setMinimumWidth(width)
        lb.setMaximumWidth(width + 40)
        lb.setWordWrap(True)
        lb.setProperty("dim", True)
        lay.addWidget(lb)
        lay.addWidget(widget, 1)
        self.widget = widget


def combo(options: Sequence[tuple[str, str]], current: str = "",
          min_chars: int = 9) -> QComboBox:
    """Выпадающий список из пар ``(значение, подпись)``.

    Минимальная ширина ограничена ``min_chars`` символами, иначе длинный пункт
    растягивал бы всю колонку настроек.
    """
    cb = QComboBox()
    for value, label in options:
        cb.addItem(label, value)
    cb.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    cb.setMinimumContentsLength(min_chars)
    set_combo(cb, current)
    return cb


def set_combo(cb: QComboBox, value: str) -> None:
    """Выбирает пункт по значению (данные роли UserRole)."""
    idx = cb.findData(value)
    cb.setCurrentIndex(idx if idx >= 0 else 0)


def combo_value(cb: QComboBox) -> str:
    """Значение выбранного пункта."""
    data = cb.currentData()
    return str(data) if data is not None else ""


def line_edit(text: str = "", placeholder: str = "") -> QLineEdit:
    """Однострочное поле ввода."""
    le = QLineEdit(text)
    le.setPlaceholderText(placeholder)
    le.setMinimumWidth(90)
    return le


def spin(lo: int, hi: int, value: int, suffix: str = "", width: int = 110) -> QSpinBox:
    """Целочисленный спинбокс фиксированной ширины."""
    sb = QSpinBox()
    sb.setRange(lo, hi)
    sb.setValue(value)
    if suffix:
        sb.setSuffix(suffix)
    sb.setFixedWidth(width)
    return sb


def vbox(*widgets: QWidget, spacing: int = 8, margins: tuple[int, int, int, int] = (10, 10, 10, 10)) -> QVBoxLayout:
    """Вертикальная раскладка из перечисленных виджетов."""
    lay = QVBoxLayout()
    lay.setSpacing(spacing)
    lay.setContentsMargins(*margins)
    for w in widgets:
        if w is None:
            lay.addStretch(1)
        else:
            lay.addWidget(w)
    return lay
