"""Общие виджеты: карточки, бейджи, таблицы, график телеметрии."""
import os

os.environ.setdefault("QT_API", "pyside6")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QFrame, QHBoxLayout, QHeaderView, QLabel, QMessageBox,
    QProgressBar, QPushButton, QScrollArea, QSizePolicy, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure

from ui.styles import MUTED, PRIMARY

ROW_HEIGHT = 42


def fmt(value, digits=1) -> str:
    """Число с десятичной запятой."""
    return f"{value:.{digits}f}".replace(".", ",")


def clear_layout(layout):
    """Удаляет все виджеты и вложенные макеты."""
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.setParent(None)
            widget.deleteLater()
        elif item.layout() is not None:
            clear_layout(item.layout())


def label(text="", name="", wrap=False) -> QLabel:
    lbl = QLabel(text)
    if name:
        lbl.setObjectName(name)
    lbl.setWordWrap(wrap)
    return lbl


def make_button(text, kind="", on_click=None) -> QPushButton:
    """kind: '' (обычная), primary, danger, link, small."""
    btn = QPushButton(text)
    if kind:
        btn.setProperty("kind", kind)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    if on_click is not None:
        btn.clicked.connect(on_click)
    return btn


def badge(text, style_map) -> QLabel:
    """Цветная метка: цвет всегда дублируется текстом."""
    bg, fg = style_map.get(text, ("#eceff4", "#475569"))
    lbl = QLabel(text)
    lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lbl.setStyleSheet(f"background: {bg}; color: {fg}; border-radius: 10px; "
                      "padding: 3px 12px; font-weight: 700; font-size: 12px;")
    lbl.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    return lbl


def badge_cell(text, style_map) -> QWidget:
    """Бейдж для ячейки таблицы (клики проходят сквозь него к строке)."""
    holder = QWidget()
    holder.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    box = QHBoxLayout(holder)
    box.setContentsMargins(8, 0, 8, 0)
    box.addWidget(badge(text, style_map))
    box.addStretch()
    return holder


class Card(QFrame):
    """Белая карточка с необязательным заголовком."""

    def __init__(self, title="", subtitle=""):
        super().__init__()
        self.setObjectName("Card")
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(18, 16, 18, 16)
        self.box.setSpacing(10)
        self.title_label = None
        if title:
            self.title_label = label(title, "CardTitle")
            self.box.addWidget(self.title_label)
        if subtitle:
            self.box.addWidget(label(subtitle, "Muted", wrap=True))


class StatCard(Card):
    """Карточка с большим числом."""

    def __init__(self, title, color=PRIMARY):
        super().__init__()
        self.box.addWidget(label(title, "Sub"))
        self.value = QLabel("—")
        self.value.setStyleSheet(f"font-size: 28px; font-weight: 700; color: {color};")
        self.hint = label("", "Muted")
        self.box.addWidget(self.value)
        self.box.addWidget(self.hint)

    def set(self, value, hint=""):
        self.value.setText(str(value))
        self.hint.setText(hint)


class BarRow(QWidget):
    """Строка «подпись — полоса — значение»."""

    def __init__(self, text, color, label_width=110):
        super().__init__()
        box = QHBoxLayout(self)
        box.setContentsMargins(0, 2, 0, 2)
        name = QLabel(text)
        name.setFixedWidth(label_width)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(12)
        self.bar.setStyleSheet(f"QProgressBar::chunk {{ background: {color}; border-radius: 6px; }}")
        self.value = QLabel("0")
        self.value.setFixedWidth(52)
        self.value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.value.setStyleSheet("font-weight: 700;")
        box.addWidget(name)
        box.addWidget(self.bar, 1)
        box.addWidget(self.value)

    def set(self, value, maximum, text=None):
        self.bar.setMaximum(1000)
        self.bar.setValue(int(1000 * value / maximum) if maximum else 0)
        self.value.setText(text if text is not None else str(value))


class PageBase(QWidget):
    """Основа экрана: прокручиваемая область, заголовок и место для кнопок."""

    def __init__(self, title, subtitle=""):
        super().__init__()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget()
        inner.setObjectName("Content")
        self.body = QVBoxLayout(inner)
        self.body.setContentsMargins(32, 24, 32, 28)
        self.body.setSpacing(16)

        header = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        self.title_label = label(title, "H1")
        self.subtitle_label = label(subtitle, "Sub")
        titles.addWidget(self.title_label)
        titles.addWidget(self.subtitle_label)
        self.actions = QHBoxLayout()
        self.actions.setSpacing(10)
        header.addLayout(titles, 1)
        header.addLayout(self.actions)
        self.body.addLayout(header)

        scroll.setWidget(inner)
        outer.addWidget(scroll)


# ---------------------------------------------------------------- таблицы

def make_table(headers, stretch_column=1, fixed=None) -> QTableWidget:
    """Таблица только для чтения с выделением целой строки.

    fixed — {номер столбца: ширина} для столбцов с бейджами и кнопками:
    их содержимое — виджеты, и автоподбор ширины его не учитывает.
    """
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().setVisible(False)
    table.verticalHeader().setDefaultSectionSize(ROW_HEIGHT)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setAlternatingRowColors(True)
    table.setShowGrid(False)
    table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    header = table.horizontalHeader()
    header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    header.setHighlightSections(False)
    header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    header.setSectionResizeMode(stretch_column, QHeaderView.ResizeMode.Stretch)
    for column, width in (fixed or {}).items():
        header.setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
        table.setColumnWidth(column, width)
    return table


def table_item(text, bold=False, color=None, data=None) -> QTableWidgetItem:
    item = QTableWidgetItem(str(text))
    if bold:
        font = item.font()
        font.setBold(True)
        item.setFont(font)
    if color:
        from PySide6.QtGui import QColor
        item.setForeground(QColor(color))
    if data is not None:
        item.setData(Qt.ItemDataRole.UserRole, data)
    return item


def fit_table_height(table: QTableWidget, min_rows=1):
    """Высота таблицы по числу строк: прокручивается страница, а не таблица."""
    rows = max(table.rowCount(), min_rows)
    table.setFixedHeight(table.horizontalHeader().height() + rows * ROW_HEIGHT + 6)


# ---------------------------------------------------------------- диалоги

def show_info(parent, text, title="InfraWatch AI 360"):
    QMessageBox.information(parent, title, text)


def show_error(parent, text, title="Қате"):
    QMessageBox.warning(parent, title, text)


def confirm(parent, text, title="Растау") -> bool:
    answer = QMessageBox.question(
        parent, title, text,
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No)
    return answer == QMessageBox.StandardButton.Yes


# ----------------------------------------------------------------- график

class TelemetryChart(FigureCanvasQTAgg):
    """Два графика: давление и температура с допустимыми пределами."""

    def __init__(self, height=300):
        self.fig = Figure(figsize=(5, 3), dpi=100, facecolor="white")
        super().__init__(self.fig)
        self.setMinimumHeight(height)

    def wheelEvent(self, event):
        event.ignore()          # колесо мыши прокручивает страницу, а не график

    def plot(self, rows, eq, anomaly_idx=()):
        self.fig.clear()
        if not rows:
            ax = self.fig.add_subplot(111)
            ax.text(0.5, 0.5, "Телеметрия дерегі жоқ", ha="center", va="center", color=MUTED)
            ax.set_axis_off()
            self.draw_idle()
            return

        x = list(range(len(rows)))
        marks = [i for i in anomaly_idx if i < len(rows)]
        axes = self.fig.subplots(2, 1, sharex=True)
        channels = [
            ("pressure", "Қысым, бар", eq["p_min"], eq["p_max"], PRIMARY),
            ("temperature", "Температура, °C", eq["t_min"], eq["t_max"], "#d9730d"),
        ]
        for ax, (field, title, lo, hi, color) in zip(axes, channels):
            values = [r[field] for r in rows]
            ax.plot(x, values, color=color, linewidth=1.8)
            ax.axhline(hi, color="#d13447", linewidth=1.1, linestyle="--")
            ax.axhline(lo, color="#d13447", linewidth=1.1, linestyle="--")
            ax.axhspan(lo, hi, color="#15865c", alpha=0.05)
            if marks:
                ax.scatter(marks, [values[i] for i in marks], color="#d13447", s=18, zorder=3)
            ax.set_title(title, loc="left", fontsize=9, color=MUTED)
            ax.grid(True, color="#edf0f5", linewidth=0.8)
            ax.tick_params(labelsize=8, colors=MUTED)
            for side in ("top", "right"):
                ax.spines[side].set_visible(False)
            for side in ("left", "bottom"):
                ax.spines[side].set_color("#d7deea")
        step = max(1, len(rows) // 6)
        ticks = x[::step]
        axes[1].set_xticks(ticks)
        axes[1].set_xticklabels([rows[i]["ts"][11:16] for i in ticks])
        self.fig.tight_layout()
        self.draw_idle()
