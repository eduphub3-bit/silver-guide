"""Вкладка «Реклама»: бренд, шаблоны, тексты, оформление, тайминги, предпросмотр."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QGridLayout, QHBoxLayout, QPushButton, QScrollArea, QSplitter,
    QVBoxLayout, QWidget,
)

from .. import fonts as fonts_mod
from .. import icons as icons_mod
from .. import styles as style_mod
from .. import templates as tpl_mod
from ..banner import ANIMS_IN, ANIMS_OUT
from ..config import AD_POSITIONS, AppConfig
from ..probe import VideoInfo
from . import widgets as W
from .preview import LivePreview

#: Человекочитаемые названия анимаций появления.
ANIM_IN_LABELS = {
    "slide_up": "Выезд снизу",
    "slide_side": "Выезд сбоку",
    "pop": "Появление с масштабом",
    "blur_in": "Из размытия",
    "unfold": "Раскрытие от иконки",
    "typewriter": "Печатная машинка",
}

#: Названия анимаций ухода.
ANIM_OUT_LABELS = {
    "reverse": "Обратная появлению",
    "fade_down": "Затухание вниз",
}

#: Названия позиций блока.
POSITION_LABELS = {
    "bottom": "Снизу по центру",
    "top": "Сверху по центру",
    "center": "По центру кадра",
    "bottom_left": "Снизу слева",
    "bottom_right": "Снизу справа",
    "top_left": "Сверху слева",
    "top_right": "Сверху справа",
}

#: Названия иконок.
ICON_LABELS = {
    "shield": "Щит с замком",
    "shield_check": "Щит с галочкой",
    "lock": "Замок",
    "globe": "Глобус",
    "bolt": "Молния",
    "speed": "Спидометр",
    "key": "Ключ",
    "wifi": "Wi-Fi",
    "eye_off": "Перечёркнутый глаз",
    "plane": "Самолётик (Telegram)",
}

#: Названия анимаций иконки.
ICON_ANIM_LABELS = {
    "none": "Без анимации",
    "pulse": "Пульсация",
    "orbit": "Точка по орбите",
    "spin": "Вращение (глобус)",
    "shield_scan": "Сканирование щита",
    "bolt_flash": "Вспышка молнии",
}

#: Варианты макета блока.
LAYOUT_LABELS = {
    "auto": "Авто (карточка для 9:16)",
    "bar": "Горизонтальная плашка",
    "card": "Вертикальная карточка",
}


class AdTab(QWidget):
    """Настройки рекламного блока с живым предпросмотром."""

    changed = Signal()

    def __init__(self, ffmpeg: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._loading = False

        self.preview = LivePreview(ffmpeg, show_banner=True, show_watermark=False)
        self.btn_frame = QPushButton("Другой кадр")
        self.btn_seed = QPushButton("Перегенерировать (новый seed)")
        self.btn_frame.clicked.connect(self.preview.another_frame)
        self.btn_seed.clicked.connect(self.preview.new_seed)

        controls = QWidget()
        cl = QVBoxLayout(controls)
        cl.setContentsMargins(12, 12, 12, 12)
        cl.setSpacing(12)
        cl.addWidget(self._brand_group())
        cl.addWidget(self._templates_group())
        cl.addWidget(self._texts_group())
        cl.addWidget(self._style_group())
        cl.addWidget(self._elements_group())
        cl.addWidget(self._timing_group())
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
        rl.addWidget(W.hint("Предпросмотр показывает случайный вариант рекламы для "
                            "выбранного файла: свой шаблон, палитру, шрифт и анимацию."))

        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(scroll)
        split.addWidget(right)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 4)
        split.setSizes([600, 560])

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(split)

    # ------------------------------------------------------------------ #
    #  Группы настроек
    # ------------------------------------------------------------------ #

    def _brand_group(self) -> QWidget:
        """Поля рекламируемого сервиса."""
        self.f_brand = W.line_edit()
        self.f_domain = W.line_edit(placeholder="myvpn.io")
        self.f_link = W.line_edit(placeholder="https://myvpn.io")
        self.f_tg = W.line_edit(placeholder="@myvpn_bot")
        self.f_promo = W.line_edit(placeholder="START30")
        self.f_discount = W.line_edit(placeholder="30% на первый месяц")
        self.f_price = W.line_edit(placeholder="99 ₽/мес")
        self.f_servers = W.line_edit(placeholder="60+")
        self.f_countries = W.line_edit(placeholder="NL, DE, US, TR")

        lay = QVBoxLayout()
        lay.setSpacing(6)
        for label, w in (
            ("Название сервиса", self.f_brand),
            ("Домен", self.f_domain),
            ("Ссылка (для QR)", self.f_link),
            ("Telegram", self.f_tg),
            ("Промокод", self.f_promo),
            ("Скидка", self.f_discount),
            ("Цена от", self.f_price),
            ("Серверов", self.f_servers),
            ("Страны (коды через запятую)", self.f_countries),
        ):
            lay.addWidget(W.Field(label, w, 170))
            w.textChanged.connect(self._emit)
        lay.addWidget(W.hint("Значения подставляются в шаблоны вместо {domain}, {promo}, "
                             "{price}, {brand}, {tg}, {discount}, {servers}."))
        return W.group("Бренд", lay)

    def _templates_group(self) -> QWidget:
        """Мультивыбор шаблонов."""
        self.templates = W.CheckList()
        self.templates.setFixedHeight(124)
        self.templates.changed.connect(self._emit)
        lay = QVBoxLayout()
        lay.setSpacing(6)
        lay.addWidget(self.templates)
        lay.addWidget(W.hint("Для каждого файла шаблон выбирается случайно из отмеченных."))
        return W.group("Шаблоны", lay)

    def _texts_group(self) -> QWidget:
        """Переопределение текстов шаблона."""
        self.headlines = W.LinesEdit("Пусто — берутся из шаблона", 4)
        self.sublines = W.LinesEdit("Например: {domain} · промокод {promo}", 3)
        self.cta = W.line_edit(placeholder="Пусто — из шаблона")
        for w in (self.headlines, self.sublines):
            w.changed.connect(self._emit)
        self.cta.textChanged.connect(self._emit)
        lay = QVBoxLayout()
        lay.setSpacing(6)
        lay.addWidget(W.hint("Заголовки — по одному в строке, вариант выбирается случайно."))
        lay.addWidget(self.headlines)
        lay.addWidget(W.hint("Подписи — по одной в строке."))
        lay.addWidget(self.sublines)
        lay.addWidget(W.Field("Кнопка CTA", self.cta, 120))
        return W.group("Тексты (заменяют шаблонные)", lay)

    def _style_group(self) -> QWidget:
        """Макет, позиция, иконка, шрифт, палитра, анимации."""
        self.layout_cb = W.combo(list(LAYOUT_LABELS.items()), "auto")
        self.styles = W.CheckList()
        self.styles.setFixedHeight(140)
        self.styles.changed.connect(self._emit)
        self.icon_cb = W.combo([("", "Из шаблона")] +
                               [(n, ICON_LABELS.get(n, n)) for n in icons_mod.ICON_NAMES], "")
        self.icon_anim_cb = W.combo([("", "Из шаблона")] +
                                    [(n, ICON_ANIM_LABELS.get(n, n)) for n in icons_mod.ICON_ANIMS], "")
        self.positions = W.CheckList()
        self.positions.setFixedHeight(120)
        self.anim_in = W.CheckList()
        self.anim_in.setFixedHeight(120)
        self.anim_out = W.CheckList()
        self.anim_out.setFixedHeight(58)
        self.fonts = W.CheckList()
        self.fonts.setFixedHeight(120)

        self.col_from = W.ColorButton("#2AABEE")
        self.col_to = W.ColorButton("#5B5BF7")
        self.use_brand_colors = QCheckBox("Использовать фирменные цвета вместо палитр шаблона")

        for cb in (self.layout_cb, self.icon_cb, self.icon_anim_cb):
            cb.currentIndexChanged.connect(self._emit)
        for cl in (self.positions, self.anim_in, self.anim_out, self.fonts):
            cl.changed.connect(self._emit)
        for cbtn in (self.col_from, self.col_to):
            cbtn.color_changed.connect(lambda _c: self._emit())
        self.use_brand_colors.toggled.connect(self._emit)

        colors_w = W.row(self.col_from, self.col_to)

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(6)
        grid.addWidget(W.Field("Макет", self.layout_cb, 100), 0, 0, 1, 2)
        grid.addWidget(W.hint("Стили блока (выбираются случайно для каждой копии)"),
                       8, 0, 1, 2)
        grid.addWidget(self.styles, 9, 0, 1, 2)
        grid.addWidget(W.Field("Иконка", self.icon_cb, 100), 1, 0)
        grid.addWidget(W.Field("Анимация", self.icon_anim_cb, 100), 1, 1)
        grid.addWidget(W.hint("Позиция блока"), 2, 0)
        grid.addWidget(W.hint("Шрифты"), 2, 1)
        grid.addWidget(self.positions, 3, 0)
        grid.addWidget(self.fonts, 3, 1)
        grid.addWidget(W.hint("Анимация появления"), 4, 0)
        grid.addWidget(W.hint("Анимация ухода"), 4, 1)
        grid.addWidget(self.anim_in, 5, 0)
        grid.addWidget(self.anim_out, 5, 1, Qt.AlignmentFlag.AlignTop)
        grid.addWidget(W.Field("Градиент бренда", colors_w, 100), 6, 0, 1, 2)
        grid.addWidget(self.use_brand_colors, 7, 0, 1, 2)
        return W.group("Оформление", grid)

    def _elements_group(self) -> QWidget:
        """Переключатели элементов и постоянных эффектов."""
        self.ch_promo = QCheckBox("Промокод (в рамке, моноширинный)")
        self.ch_promo_pulse = QCheckBox("Пульсация промокода")
        self.ch_price = QCheckBox("Цена")
        self.ch_cta = QCheckBox("Кнопка CTA")
        self.ch_qr = QCheckBox("QR-код со ссылкой")
        self.ch_utm = QCheckBox("Добавлять UTM-метку в ссылку QR")
        self.ch_flags = QCheckBox("Флаги стран и счётчик серверов")
        self.ch_speed = QCheckBox("Индикатор скорости")
        self.ch_shine = QCheckBox("Блик по плашке")
        self.ch_glow = QCheckBox("Свечение вокруг иконки")
        self.ch_float = QCheckBox("Лёгкое покачивание")
        self.ch_underline = QCheckBox("Подчёркивание домена")

        boxes = [self.ch_promo, self.ch_promo_pulse, self.ch_price, self.ch_cta,
                 self.ch_qr, self.ch_utm, self.ch_flags, self.ch_speed,
                 self.ch_shine, self.ch_glow, self.ch_float, self.ch_underline]
        col = QVBoxLayout()
        col.setSpacing(2)
        for b in boxes:
            b.toggled.connect(self._emit)
            col.addWidget(b)
        col.addWidget(W.hint("QR отрисовывается ровно под размер блока: если он выйдет "
                             "нечитаемым, будет пропущен с предупреждением в логе."))
        return W.group("Элементы и эффекты", col)

    def _timing_group(self) -> QWidget:
        """Число показов, длительности и размеры."""
        self.shows_min = W.spin(1, 5, 1, width=70)
        self.shows_max = W.spin(1, 5, 3, width=70)
        self.hold_min = W.FloatSlider(0.5, 20.0, 0.1, 1, " с")
        self.hold_max = W.FloatSlider(0.5, 20.0, 0.1, 1, " с")
        self.in_min = W.FloatSlider(0.1, 2.0, 0.05, 2, " с")
        self.in_max = W.FloatSlider(0.1, 2.0, 0.05, 2, " с")
        self.out_min = W.FloatSlider(0.1, 2.0, 0.05, 2, " с")
        self.out_max = W.FloatSlider(0.1, 2.0, 0.05, 2, " с")
        self.guard = W.FloatSlider(0.0, 5.0, 0.1, 1, " с")
        self.height_min = W.FloatSlider(3.0, 30.0, 0.1, 1, " %")
        self.height_max = W.FloatSlider(3.0, 30.0, 0.1, 1, " %")
        self.margin = W.FloatSlider(0.5, 30.0, 0.1, 1, " %")
        self.margin_x = W.FloatSlider(0.5, 30.0, 0.1, 1, " %")
        self.margin_jitter = W.FloatSlider(0.0, 5.0, 0.1, 1, " %")
        self.opacity_min = W.FloatSlider(0.3, 1.0, 0.01, 2)
        self.opacity_max = W.FloatSlider(0.3, 1.0, 0.01, 2)
        self.fps = W.spin(10, 60, 30, " к/с")
        self.fps_row = W.row(self.fps)

        for w in (self.hold_min, self.hold_max, self.in_min, self.in_max, self.out_min,
                  self.out_max, self.guard, self.height_min, self.height_max,
                  self.margin, self.margin_x, self.margin_jitter,
                  self.opacity_min, self.opacity_max):
            w.changed.connect(lambda _v: self._emit())
        for w in (self.shows_min, self.shows_max, self.fps):
            w.valueChanged.connect(lambda _v: self._emit())

        shows_w = W.row(self.shows_min, self.shows_max)

        lay = QVBoxLayout()
        lay.setSpacing(4)
        lay.addWidget(W.Field("Показов за ролик (от/до)", shows_w, 190))
        for label, w in (
            ("Удержание, от", self.hold_min), ("Удержание, до", self.hold_max),
            ("Появление, от", self.in_min), ("Появление, до", self.in_max),
            ("Уход, от", self.out_min), ("Уход, до", self.out_max),
            ("Отступ от краёв ролика", self.guard),
            ("Высота блока, от", self.height_min), ("Высота блока, до", self.height_max),
            ("Отступ сверху/снизу", self.margin),
            ("Отступ по бокам", self.margin_x),
            ("Разброс отступа", self.margin_jitter),
            ("Прозрачность, от", self.opacity_min), ("Прозрачность, до", self.opacity_max),
            ("Кадров в секунду", self.fps_row),
        ):
            lay.addWidget(W.Field(label, w, 190))
        lay.addWidget(W.hint("Высота и вертикальный отступ — в процентах от высоты кадра, "
                             "боковой отступ — от ширины. Поэтому блок одинаково выглядит "
                             "на 720p, 1080p, 4K и 9:16, а подняв его повыше, вы не теряете "
                             "ширину."))
        return W.group("Тайминги и размеры", lay)

    # ------------------------------------------------------------------ #

    def _emit(self) -> None:
        """Сообщает об изменении настроек (кроме момента загрузки)."""
        if not self._loading:
            self.changed.emit()

    def set_source(self, path: str, info: VideoInfo | None) -> None:
        """Меняет файл-источник для предпросмотра."""
        self.preview.set_source(path, info)

    # ------------------------------------------------------------------ #
    #  Конфиг ↔ виджеты
    # ------------------------------------------------------------------ #

    def load(self, cfg: AppConfig) -> None:
        """Показывает настройки из конфига."""
        self._loading = True
        b, ad = cfg.brand, cfg.ad
        self.f_brand.setText(b.brand)
        self.f_domain.setText(b.domain)
        self.f_link.setText(b.link)
        self.f_tg.setText(b.telegram)
        self.f_promo.setText(b.promo)
        self.f_discount.setText(b.discount)
        self.f_price.setText(b.price)
        self.f_servers.setText(b.servers)
        self.f_countries.setText(", ".join(b.countries))
        self.col_from.set_color(b.color_from)
        self.col_to.set_color(b.color_to)
        self.use_brand_colors.setChecked(b.use_brand_colors)

        all_t = tpl_mod.load_templates()
        checked = ad.template_ids or [t.id for t in all_t]
        self.templates.fill([(t.id, f"{t.name} · {t.id}") for t in all_t], checked)

        self.headlines.set_lines(ad.headline_override)
        self.sublines.set_lines(ad.subline_override)
        self.cta.setText(ad.cta_override)

        W.set_combo(self.layout_cb, ad.layout)
        W.set_combo(self.icon_cb, ad.icon)
        W.set_combo(self.icon_anim_cb, ad.icon_anim)
        self.positions.fill([(p, POSITION_LABELS.get(p, p)) for p in AD_POSITIONS],
                            ad.positions)
        self.anim_in.fill([(a, ANIM_IN_LABELS.get(a, a)) for a in ANIMS_IN], ad.anim_in)
        self.anim_out.fill([(a, ANIM_OUT_LABELS.get(a, a)) for a in ANIMS_OUT], ad.anim_out)
        self.fonts.fill([(f, f.replace(".ttf", "")) for f in fonts_mod.available_fonts()],
                        ad.fonts)
        self.styles.fill(style_mod.labels(), ad.styles or list(style_mod.STYLE_IDS))

        self.ch_promo.setChecked(ad.show_promo)
        self.ch_promo_pulse.setChecked(ad.promo_pulse)
        self.ch_price.setChecked(ad.show_price)
        self.ch_cta.setChecked(ad.show_cta)
        self.ch_qr.setChecked(ad.show_qr)
        self.ch_utm.setChecked(ad.qr_utm)
        self.ch_flags.setChecked(ad.show_flags)
        self.ch_speed.setChecked(ad.show_speed)
        self.ch_shine.setChecked(ad.fx_shine)
        self.ch_glow.setChecked(ad.fx_glow)
        self.ch_float.setChecked(ad.fx_float)
        self.ch_underline.setChecked(ad.fx_underline)

        self.shows_min.setValue(ad.shows_min)
        self.shows_max.setValue(ad.shows_max)
        self.hold_min.set_value(ad.hold_min)
        self.hold_max.set_value(ad.hold_max)
        self.in_min.set_value(ad.in_dur_min)
        self.in_max.set_value(ad.in_dur_max)
        self.out_min.set_value(ad.out_dur_min)
        self.out_max.set_value(ad.out_dur_max)
        self.guard.set_value(ad.edge_guard)
        self.height_min.set_value(ad.height_pct_min * 100)
        self.height_max.set_value(ad.height_pct_max * 100)
        self.margin.set_value(ad.margin_pct * 100)
        self.margin_x.set_value(ad.margin_x_pct * 100)
        self.margin_jitter.set_value(ad.margin_jitter * 100)
        self.opacity_min.set_value(ad.opacity_min)
        self.opacity_max.set_value(ad.opacity_max)
        self.fps.setValue(ad.fps)
        self._loading = False

    def apply(self, cfg: AppConfig) -> None:
        """Переносит значения виджетов в конфиг."""
        b, ad = cfg.brand, cfg.ad
        b.brand = self.f_brand.text().strip()
        b.domain = self.f_domain.text().strip()
        b.link = self.f_link.text().strip() or b.domain
        b.telegram = self.f_tg.text().strip()
        b.promo = self.f_promo.text().strip()
        b.discount = self.f_discount.text().strip()
        b.price = self.f_price.text().strip()
        b.servers = self.f_servers.text().strip()
        b.countries = [c.strip().upper() for c in self.f_countries.text().split(",") if c.strip()]
        b.color_from = self.col_from.color()
        b.color_to = self.col_to.color()
        b.use_brand_colors = self.use_brand_colors.isChecked()

        ad.template_ids = self.templates.checked()
        ad.headline_override = self.headlines.lines()
        ad.subline_override = self.sublines.lines()
        ad.cta_override = self.cta.text().strip()

        ad.layout = W.combo_value(self.layout_cb)
        ad.icon = W.combo_value(self.icon_cb)
        ad.icon_anim = W.combo_value(self.icon_anim_cb)
        ad.positions = self.positions.checked() or ["bottom"]
        ad.anim_in = self.anim_in.checked() or list(ANIMS_IN)
        ad.anim_out = self.anim_out.checked() or list(ANIMS_OUT)
        ad.fonts = self.fonts.checked() or list(fonts_mod.available_fonts()[:1])
        ad.styles = self.styles.checked() or list(style_mod.STYLE_IDS)

        ad.show_promo = self.ch_promo.isChecked()
        ad.promo_pulse = self.ch_promo_pulse.isChecked()
        ad.show_price = self.ch_price.isChecked()
        ad.show_cta = self.ch_cta.isChecked()
        ad.show_qr = self.ch_qr.isChecked()
        ad.qr_utm = self.ch_utm.isChecked()
        ad.show_flags = self.ch_flags.isChecked()
        ad.show_speed = self.ch_speed.isChecked()
        ad.fx_shine = self.ch_shine.isChecked()
        ad.fx_glow = self.ch_glow.isChecked()
        ad.fx_float = self.ch_float.isChecked()
        ad.fx_underline = self.ch_underline.isChecked()

        ad.shows_min = self.shows_min.value()
        ad.shows_max = max(self.shows_min.value(), self.shows_max.value())
        ad.hold_min, ad.hold_max = self.hold_min.value(), self.hold_max.value()
        ad.in_dur_min, ad.in_dur_max = self.in_min.value(), self.in_max.value()
        ad.out_dur_min, ad.out_dur_max = self.out_min.value(), self.out_max.value()
        ad.edge_guard = self.guard.value()
        ad.height_pct_min = self.height_min.value() / 100
        ad.height_pct_max = self.height_max.value() / 100
        ad.margin_pct = self.margin.value() / 100
        ad.margin_x_pct = self.margin_x.value() / 100
        ad.margin_jitter = self.margin_jitter.value() / 100
        ad.opacity_min, ad.opacity_max = self.opacity_min.value(), self.opacity_max.value()
        ad.fps = self.fps.value()
