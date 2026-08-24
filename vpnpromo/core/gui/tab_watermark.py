"""Вкладка «Вотермарк»: постоянный знак в углу кадра."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QFileDialog, QHBoxLayout, QPushButton, QScrollArea, QSplitter,
    QVBoxLayout, QWidget,
)

from .. import fonts as fonts_mod
from .. import icons as icons_mod
from ..config import CORNERS, AppConfig
from ..probe import VideoInfo
from . import widgets as W
from .preview import LivePreview
from .tab_ad import ICON_LABELS

#: Названия углов кадра.
CORNER_LABELS = {
    "top_left": "Сверху слева",
    "top_right": "Сверху справа",
    "bottom_left": "Снизу слева",
    "bottom_right": "Снизу справа",
    "random": "Случайный угол",
}


class WatermarkTab(QWidget):
    """Настройки постоянного вотермарка с предпросмотром."""

    changed = Signal()

    def __init__(self, ffmpeg: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._loading = False

        self.preview = LivePreview(ffmpeg, show_banner=False, show_watermark=True)
        self.btn_frame = QPushButton("Другой кадр")
        self.btn_seed = QPushButton("Другой случайный угол")
        self.btn_frame.clicked.connect(self.preview.another_frame)
        self.btn_seed.clicked.connect(self.preview.new_seed)

        self.enabled = QCheckBox("Накладывать вотермарк")
        self.mode = W.combo([("text", "Текст"), ("image", "Своя картинка PNG")], "text")
        self.text = W.line_edit("{domain}", "{domain} · {tg}")
        self.image_path = W.line_edit(placeholder="Путь к PNG с прозрачностью")
        btn_img = QPushButton("Обзор…")
        btn_img.clicked.connect(self._pick_image)
        img_row = QHBoxLayout()
        img_row.addWidget(self.image_path, 1)
        img_row.addWidget(btn_img)
        img_wrap = W.wrap(img_row)

        self.with_icon = QCheckBox("Мини-иконка слева от текста")
        self.icon = W.combo([(n, ICON_LABELS.get(n, n)) for n in icons_mod.ICON_NAMES], "shield")
        self.font = W.combo([(f, f.replace(".ttf", "")) for f in fonts_mod.available_fonts()],
                            "Inter.ttf")
        self.color = W.ColorButton("#FFFFFF")
        self.shadow = QCheckBox("Тень и обводка (читаемость на светлом фоне)")

        self.corner = W.combo([(c, CORNER_LABELS[c]) for c in CORNERS] +
                              [("random", CORNER_LABELS["random"])], "bottom_right")
        self.size = W.FloatSlider(1.0, 15.0, 0.1, 1, " %")
        self.margin = W.FloatSlider(0.5, 15.0, 0.1, 1, " %")
        self.opacity = W.FloatSlider(0.05, 1.0, 0.01, 2)
        self.opacity_jitter = W.FloatSlider(0.0, 0.2, 0.01, 2)
        self.fade_in = W.FloatSlider(0.0, 5.0, 0.1, 1, " с")

        self.roam = QCheckBox("Кочующий вотермарк (мешает автообрезке)")
        self.roam_interval = W.FloatSlider(2.0, 60.0, 0.5, 1, " с")
        self.roam_fade = W.FloatSlider(0.1, 2.0, 0.05, 2, " с")

        controls = QWidget()
        cl = QVBoxLayout(controls)
        cl.setContentsMargins(12, 12, 12, 12)
        cl.setSpacing(12)

        main = QVBoxLayout()
        main.setSpacing(6)
        main.addWidget(self.enabled)
        main.addWidget(W.Field("Режим", self.mode, 170))
        main.addWidget(W.Field("Текст", self.text, 170))
        main.addWidget(W.hint("Поддерживаются подстановки {domain}, {tg}, {brand}, {promo}."))
        main.addWidget(W.Field("Картинка", img_wrap, 170))
        main.addWidget(self.with_icon)
        main.addWidget(W.Field("Иконка", self.icon, 170))
        main.addWidget(W.Field("Шрифт", self.font, 170))
        main.addWidget(W.Field("Цвет", W.row(self.color), 170))
        main.addWidget(self.shadow)
        cl.addWidget(W.group("Содержимое", main))

        place = QVBoxLayout()
        place.setSpacing(4)
        place.addWidget(W.Field("Угол", self.corner, 170))
        place.addWidget(W.Field("Размер (от высоты кадра)", self.size, 170))
        place.addWidget(W.Field("Отступ от края", self.margin, 170))
        place.addWidget(W.Field("Прозрачность", self.opacity, 170))
        place.addWidget(W.Field("Разброс прозрачности", self.opacity_jitter, 170))
        place.addWidget(W.Field("Плавное появление", self.fade_in, 170))
        cl.addWidget(W.group("Размещение", place))

        roam = QVBoxLayout()
        roam.setSpacing(4)
        roam.addWidget(self.roam)
        roam.addWidget(W.Field("Интервал переезда", self.roam_interval, 170))
        roam.addWidget(W.Field("Длительность перехода", self.roam_fade, 170))
        roam.addWidget(W.hint("Раз в интервал знак плавно гаснет и появляется в другом углу."))
        cl.addWidget(W.group("Кочующий режим", roam))
        cl.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidget(controls)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(12, 12, 12, 12)
        rl.setSpacing(8)
        rl.addWidget(self.preview, 1)
        row = QHBoxLayout()
        row.addWidget(self.btn_frame)
        row.addWidget(self.btn_seed)
        row.addStretch(1)
        rl.addLayout(row)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(scroll)
        split.addWidget(right)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 4)
        split.setSizes([580, 580])

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(split)

        for cb in (self.enabled, self.with_icon, self.shadow, self.roam):
            cb.toggled.connect(self._emit)
        for c in (self.mode, self.icon, self.font, self.corner):
            c.currentIndexChanged.connect(self._emit)
        for le in (self.text, self.image_path):
            le.textChanged.connect(lambda _t: self._emit())
        self.color.color_changed.connect(lambda _c: self._emit())
        for sl in (self.size, self.margin, self.opacity, self.opacity_jitter,
                   self.fade_in, self.roam_interval, self.roam_fade):
            sl.changed.connect(lambda _v: self._emit())
        self.mode.currentIndexChanged.connect(self._sync_mode)

    # ------------------------------------------------------------------ #

    def _pick_image(self) -> None:
        """Диалог выбора PNG для вотермарка."""
        path, _ = QFileDialog.getOpenFileName(self, "Картинка вотермарка", "",
                                              "Изображения (*.png *.webp);;Все файлы (*)")
        if path:
            self.image_path.setText(path)

    def _sync_mode(self) -> None:
        """Включает поля, относящиеся к выбранному режиму."""
        text_mode = W.combo_value(self.mode) == "text"
        for w in (self.text, self.with_icon, self.icon, self.font, self.color, self.shadow):
            w.setEnabled(text_mode)
        self.image_path.setEnabled(not text_mode)

    def _emit(self) -> None:
        """Сообщает об изменении настроек."""
        if not self._loading:
            self.changed.emit()

    def set_source(self, path: str, info: VideoInfo | None) -> None:
        """Меняет файл-источник для предпросмотра."""
        self.preview.set_source(path, info)

    # ------------------------------------------------------------------ #

    def load(self, cfg: AppConfig) -> None:
        """Показывает настройки вотермарка."""
        self._loading = True
        w = cfg.watermark
        self.enabled.setChecked(w.enabled)
        W.set_combo(self.mode, w.mode)
        self.text.setText(w.text)
        self.image_path.setText(w.image_path)
        self.with_icon.setChecked(w.with_icon)
        W.set_combo(self.icon, w.icon)
        W.set_combo(self.font, w.font)
        self.color.set_color(w.color)
        self.shadow.setChecked(w.shadow)
        W.set_combo(self.corner, w.corner)
        self.size.set_value(w.size_pct * 100)
        self.margin.set_value(w.margin_pct * 100)
        self.opacity.set_value(w.opacity)
        self.opacity_jitter.set_value(w.opacity_jitter)
        self.fade_in.set_value(w.fade_in)
        self.roam.setChecked(w.roam)
        self.roam_interval.set_value(w.roam_interval)
        self.roam_fade.set_value(w.roam_fade)
        self._sync_mode()
        self._loading = False

    def apply(self, cfg: AppConfig) -> None:
        """Переносит значения виджетов в конфиг."""
        w = cfg.watermark
        w.enabled = self.enabled.isChecked()
        w.mode = W.combo_value(self.mode)
        w.text = self.text.text()
        w.image_path = self.image_path.text().strip()
        w.with_icon = self.with_icon.isChecked()
        w.icon = W.combo_value(self.icon)
        w.font = W.combo_value(self.font)
        w.color = self.color.color()
        w.shadow = self.shadow.isChecked()
        w.corner = W.combo_value(self.corner)
        w.size_pct = self.size.value() / 100
        w.margin_pct = self.margin.value() / 100
        w.opacity = self.opacity.value()
        w.opacity_jitter = self.opacity_jitter.value()
        w.fade_in = self.fade_in.value()
        w.roam = self.roam.isChecked()
        w.roam_interval = self.roam_interval.value()
        w.roam_fade = self.roam_fade.value()
