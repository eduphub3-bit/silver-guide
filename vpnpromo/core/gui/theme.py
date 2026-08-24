"""Тёмная тема оформления (QSS) и палитра приложения."""

from __future__ import annotations

#: Основные цвета интерфейса.
COLORS = {
    "bg": "#15171C",
    "bg_alt": "#1B1E25",
    "panel": "#20242C",
    "panel_hi": "#262B34",
    "border": "#31374232",
    "line": "#313742",
    "text": "#E6E9EF",
    "text_dim": "#9AA3B2",
    "accent": "#2AABEE",
    "accent_hi": "#4FC0F5",
    "accent_dim": "#1B7FB4",
    "ok": "#22C55E",
    "warn": "#F59E0B",
    "err": "#EF4444",
}

QSS = """
* { font-size: 13px; }

QWidget {
    background: #15171C;
    color: #E6E9EF;
    selection-background-color: #2AABEE;
    selection-color: #06121B;
}

QMainWindow, QDialog { background: #15171C; }

/* контейнеры и подписи не должны рисовать собственный фон поверх группы */
QLabel, QCheckBox, QRadioButton, QSlider, QSplitter,
QScrollArea, QScrollArea > QWidget, QScrollArea > QWidget > QWidget,
QWidget[transparent="true"] { background: transparent; }
QTabWidget, QTabWidget > QWidget { background: transparent; }

QToolTip {
    background: #262B34; color: #E6E9EF;
    border: 1px solid #3A424F; padding: 5px 7px; border-radius: 4px;
}

/* --- вкладки --- */
QTabWidget::pane {
    border: 1px solid #313742; border-radius: 8px;
    background: #1B1E25; top: -1px;
}
QTabBar::tab {
    background: transparent; color: #9AA3B2;
    padding: 9px 18px; margin-right: 2px;
    border: 1px solid transparent; border-bottom: none;
    border-top-left-radius: 8px; border-top-right-radius: 8px;
}
QTabBar::tab:selected {
    background: #1B1E25; color: #E6E9EF;
    border-color: #313742;
}
QTabBar::tab:hover:!selected { color: #E6E9EF; }

/* --- группы --- */
QGroupBox {
    border: 1px solid #313742; border-radius: 8px;
    margin-top: 14px; padding-top: 10px; background: #20242C;
}
QGroupBox::title {
    subcontrol-origin: margin; subcontrol-position: top left;
    left: 12px; padding: 0 6px; color: #9AA3B2;
    font-weight: 600; text-transform: uppercase; font-size: 11px;
}

/* --- кнопки --- */
QPushButton {
    background: #262B34; border: 1px solid #3A424F;
    border-radius: 6px; padding: 7px 14px; color: #E6E9EF;
}
QPushButton:hover { background: #2E343F; border-color: #4A5462; }
QPushButton:pressed { background: #1F242C; }
QPushButton:disabled { color: #5A6373; background: #1E222A; border-color: #2A2F38; }
QPushButton[accent="true"] {
    background: #2AABEE; border-color: #2AABEE; color: #06121B; font-weight: 600;
}
QPushButton[accent="true"]:hover { background: #4FC0F5; border-color: #4FC0F5; }
QPushButton[accent="true"]:disabled { background: #1F5470; border-color: #1F5470; color: #7E90A0; }
QPushButton[danger="true"] { border-color: #6B3038; }
QPushButton[danger="true"]:hover { background: #3A2429; border-color: #A03B46; }

/* --- поля ввода --- */
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background: #1A1D24; border: 1px solid #333A45;
    border-radius: 6px; padding: 6px 8px; color: #E6E9EF;
    selection-background-color: #2AABEE;
}
QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus,
QDoubleSpinBox:focus, QComboBox:focus { border-color: #2AABEE; }
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled,
QComboBox:disabled, QPlainTextEdit:disabled { color: #5A6373; background: #171A20; }

QDoubleSpinBox[compact="true"], QSpinBox[compact="true"] { padding: 1px 4px; }

QComboBox::drop-down { border: none; width: 20px; }
QComboBox::down-arrow {
    image: none; border-left: 4px solid transparent; border-right: 4px solid transparent;
    border-top: 5px solid #9AA3B2; margin-right: 8px;
}
QComboBox QAbstractItemView {
    background: #20242C; border: 1px solid #3A424F;
    selection-background-color: #2AABEE; selection-color: #06121B;
    outline: none;
}
QSpinBox::up-button, QDoubleSpinBox::up-button,
QSpinBox::down-button, QDoubleSpinBox::down-button { width: 16px; background: #262B34; border: none; }
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {
    border-left: 3px solid transparent; border-right: 3px solid transparent;
    border-bottom: 4px solid #9AA3B2;
}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {
    border-left: 3px solid transparent; border-right: 3px solid transparent;
    border-top: 4px solid #9AA3B2;
}

/* --- чекбоксы --- */
QCheckBox, QRadioButton { spacing: 8px; }
QCheckBox::indicator, QRadioButton::indicator { width: 16px; height: 16px; }
QCheckBox::indicator {
    border: 1px solid #4A5462; border-radius: 4px; background: #1A1D24;
}
QCheckBox::indicator:checked {
    background: #2AABEE; border-color: #2AABEE;
    image: none;
}
QCheckBox::indicator:disabled { border-color: #2E343F; background: #171A20; }

/* --- слайдеры --- */
QSlider::groove:horizontal {
    height: 4px; background: #2E343F; border-radius: 2px;
}
QSlider::sub-page:horizontal { background: #2AABEE; border-radius: 2px; }
QSlider::handle:horizontal {
    background: #E6E9EF; width: 14px; height: 14px;
    margin: -6px 0; border-radius: 7px;
}
QSlider::handle:horizontal:hover { background: #FFFFFF; }
QSlider::handle:horizontal:disabled { background: #4A5462; }

/* --- таблицы и списки --- */
QTableWidget, QListWidget, QTreeWidget {
    background: #1A1D24; border: 1px solid #313742;
    border-radius: 8px; gridline-color: #262B34;
    alternate-background-color: #1D212829;
}
QHeaderView::section {
    background: #20242C; color: #9AA3B2; padding: 7px 8px;
    border: none; border-right: 1px solid #262B34; border-bottom: 1px solid #313742;
    font-weight: 600;
}
QTableWidget::item, QListWidget::item { padding: 4px 6px; }
QTableWidget::item:selected, QListWidget::item:selected {
    background: #234456; color: #E6E9EF;
}
QListWidget::indicator {
    width: 15px; height: 15px; border: 1px solid #4A5462;
    border-radius: 4px; background: #1A1D24;
}
QListWidget::indicator:checked { background: #2AABEE; border-color: #2AABEE; }

/* --- прогресс --- */
QProgressBar {
    background: #1A1D24; border: 1px solid #313742;
    border-radius: 6px; text-align: center; color: #C7CEDA; height: 16px;
}
QProgressBar::chunk { background: #2AABEE; border-radius: 5px; }

/* --- прочее --- */
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: #3A424F; border-radius: 5px; min-height: 24px; }
QScrollBar::handle:vertical:hover { background: #4A5462; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: #3A424F; border-radius: 5px; min-width: 24px; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

QSplitter::handle { background: #262B34; }
QMenu { background: #20242C; border: 1px solid #3A424F; padding: 4px; }
QMenu::item { padding: 6px 24px 6px 14px; border-radius: 4px; }
QMenu::item:selected { background: #2AABEE; color: #06121B; }
QMenuBar { background: #15171C; }
QMenuBar::item { padding: 6px 12px; background: transparent; }
QMenuBar::item:selected { background: #262B34; border-radius: 4px; }
QStatusBar { background: #15171C; color: #9AA3B2; }
QLabel[dim="true"] { color: #9AA3B2; }
QLabel[hint="true"] { color: #7C8595; font-size: 11px; }
QFrame[line="true"] { background: #262B34; max-height: 1px; border: none; }
"""


def apply(app) -> None:
    """Применяет тёмную тему к приложению."""
    app.setStyle("Fusion")
    app.setStyleSheet(QSS)
