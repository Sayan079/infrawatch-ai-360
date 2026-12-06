"""Экран «Жабдықтар тізілімі»: таблица, паспорт оборудования, форма добавления/редактирования."""
import os
import re
import shutil

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout,
    QLineEdit, QPlainTextEdit, QSpinBox, QStackedWidget, QVBoxLayout, QWidget,
)

import reports
from database import EQUIPMENT_TYPES, STATUSES, to_display, to_iso
from decision import LEVELS, risk_level
from ui.styles import RISK_STYLE, STATUS_STYLE, TASK_STYLE
from ui.widgets import (
    Card, PageBase, TelemetryChart, badge, badge_cell, confirm, fit_table_height,
    fmt, label, make_button, make_table, show_error, show_info, table_item,
)

ATTACH_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                          "attachments")
RANGE_RE = re.compile(r"^\s*(-?\d+(?:[.,]\d+)?)\s*[-–—]\s*(-?\d+(?:[.,]\d+)?)\s*$")


def parse_range(text):
    """'4,0–8,5' → (4.0, 8.5). Возвращает None, если формат неверный или min ≥ max."""
    match = RANGE_RE.match(text or "")
    if not match:
        return None
    low, high = (float(g.replace(",", ".")) for g in match.groups())
    return (low, high) if low < high else None


def format_range(low, high) -> str:
    return f"{fmt(low)}–{fmt(high)}"


# ======================================================================
class RegistryPage(QWidget):
    """Контейнер из трёх видов: список → паспорт → форма."""

    open_diagnostics = Signal(int)
    create_task = Signal(int)
    changed = Signal()

    def __init__(self, db):
        super().__init__()
        self.db = db
        self.stack = QStackedWidget()
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self.stack)

        self.list_view = ListView(db, self)
        self.passport_view = PassportView(db, self)
        self.form_view = FormView(db, self)
        for view in (self.list_view, self.passport_view, self.form_view):
            self.stack.addWidget(view)

    def refresh(self):
        self.show_list()

    def show_list(self, search=None):
        if search is not None:
            self.list_view.search.setText(search)
        self.list_view.refresh()
        self.stack.setCurrentWidget(self.list_view)

    def show_passport(self, eid):
        if self.db.get_equipment(eid) is None:
            self.show_list()
            return
        self.passport_view.load(eid)
        self.stack.setCurrentWidget(self.passport_view)

    def show_form(self, eid=None):
        self.form_view.load(eid)
        self.stack.setCurrentWidget(self.form_view)


# ======================================================================
class ListView(PageBase):
    """Таблица оборудования с поиском и фильтрами."""

    def __init__(self, db, page: RegistryPage):
        super().__init__("Жабдықтар тізілімі",
                         "Нысандар мен техникалық деректерді бір жерден қарау")
        self.db = db
        self.page = page

        self.sort_by = "id"
        self.descending = False
        self.sort_column = -1
        if db.can("equipment.create"):
            self.actions.addWidget(make_button("Импорттау", on_click=self.import_excel))
        if db.can("reports.export"):
            self.actions.addWidget(make_button("Excel-ге шығару", on_click=self.export_excel))
        if db.can("equipment.create"):
            self.actions.addWidget(
                make_button("+ Жабдық қосу", "primary", lambda: page.show_form(None)))

        # --- строка поиска и фильтры
        filters = Card()
        row = QHBoxLayout()
        row.setSpacing(10)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Код, атау, өндіруші, үлгі...")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.refresh_table)
        row.addWidget(self.search, 2)
        self.site = QComboBox()
        self.type = QComboBox()
        self.status = QComboBox()
        self.risk = QComboBox()
        for combo in (self.site, self.type, self.status, self.risk):
            combo.currentIndexChanged.connect(self.refresh_table)
            row.addWidget(combo, 1)
        self.archived = QCheckBox("Архивті көрсету")
        self.archived.toggled.connect(self.refresh_table)
        row.addWidget(self.archived)
        row.addWidget(make_button("Тазалау", "link", self.reset_filters))
        filters.box.addLayout(row)

        extra = QHBoxLayout()
        extra.setSpacing(10)

        extra.addWidget(label("Қызмет көрсету:", "FieldLabel"))

        self.maintenance = QComboBox()

        for title, value in (
            ("Барлығы", ""),
            ("Мерзімі өткен", "overdue"),
            ("Алдағы 7 күн", "upcoming"),
            ("Кейін жоспарланған", "scheduled"),
            ("Жоспарланбаған", "unscheduled")
        ):
            self.maintenance.addItem(title, value)

        self.maintenance.currentIndexChanged.connect(
            self.refresh_table
        )

        extra.addWidget(self.maintenance)

        extra.addWidget(label(
            "Сұрыптау үшін баған атауын басыңыз.",
            "Muted"
        ), 1)

        filters.box.addLayout(extra)
        self.body.addWidget(filters)

        # --- таблица
        card = Card()
        head = QHBoxLayout()
        head.addWidget(label("Тіркелген жабдық", "CardTitle"), 1)
        self.counter = label("", "Muted")
        head.addWidget(self.counter)
        card.box.addLayout(head)
        self.table = make_table(
            ["КОД", "ЖАБДЫҚ АТАУЫ", "НЫСАН", "КҮЙІ", "ҚАУІП", "СОҢҒЫ ТО", "КЕЛЕСІ ТО", "R"],
            fixed={3: 150, 4: 120})
        self.table.setCursor(Qt.CursorShape.PointingHandCursor)
        self.table.cellClicked.connect(self.open_row)

        header = self.table.horizontalHeader()
        header.setSectionsClickable(True)
        header.sectionClicked.connect(self.sort_equipment)
        header.setSortIndicatorShown(False)
        card.box.addWidget(self.table)
        self.empty = label("Сүзгіге сәйкес жабдық табылмады", "Muted")
        card.box.addWidget(self.empty)
        card.box.addWidget(label(
            "Жолды таңдасаңыз, техникалық паспорт, телеметрия және қызмет көрсету тарихы ашылады.",
            "Muted"))
        self.body.addWidget(card)
        self.body.addStretch()

    # -------------------------------------------------------------
    def _fill_combo(self, combo, title, values):
        """Обновляет список фильтра и сохраняет выбранное значение."""
        current = combo.currentData()
        combo.blockSignals(True)
        combo.clear()
        combo.addItem(f"{title}: барлығы", "")
        for value in values:
            combo.addItem(value, value)
        index = combo.findData(current)
        combo.setCurrentIndex(index if index >= 0 else 0)
        combo.blockSignals(False)

    def refresh(self):
        self._fill_combo(self.site, "Нысан", self.db.distinct_values("site"))
        self._fill_combo(self.type, "Жабдық түрі", self.db.distinct_values("type"))
        self._fill_combo(self.status, "Күйі", STATUSES)
        self._fill_combo(self.risk, "Қауіп деңгейі", LEVELS)
        self.refresh_table()

    def reset_filters(self):
        self.search.clear()
        for combo in (self.site, self.type, self.status, self.risk):
            combo.setCurrentIndex(0)
        self.archived.setChecked(False)

        self.maintenance.setCurrentIndex(0)
        self.sort_by = "id"
        self.descending = False
        self.sort_column = -1
        self.table.horizontalHeader().setSortIndicatorShown(False)
        self.refresh_table()

    def current_rows(self):
        """Строки с учётом поиска и фильтров (они же уходят в экспорт)."""
        return self.db.list_equipment(
            search=self.search.text(),
            site=self.site.currentData() or "",
            type_=self.type.currentData() or "",
            status=self.status.currentData() or "",
            risk=self.risk.currentData() or "",
            include_archived=self.archived.isChecked(),

            maintenance=self.maintenance.currentData() or "",
            sort_by=self.sort_by,
            descending=self.descending,
        )

    def sort_equipment(self, column):
        fields = (
            "code", "name", "site", "status",
            "risk", "last_service", "next_service", "risk"
        )

        if not 0 <= column < len(fields):
            return

        if self.sort_column == column:
            self.descending = not self.descending
        else:
            self.descending = column in (4, 7)

        self.sort_column = column
        self.sort_by = fields[column]

        header = self.table.horizontalHeader()

        header.setSortIndicator(
            column,
            Qt.SortOrder.DescendingOrder
            if self.descending
            else Qt.SortOrder.AscendingOrder
        )

        header.setSortIndicatorShown(True)
        self.refresh_table()

    def refresh_table(self):
        rows = self.current_rows()
        total = len(self.db.list_equipment(include_archived=self.archived.isChecked()))
        self.counter.setText(f"{len(rows)} / {total}")
        self.table.setRowCount(len(rows))
        for i, e in enumerate(rows):
            self.table.setItem(i, 0, table_item(e["code"], bold=True, color="#2f5fe8", data=e["id"]))
            self.table.setItem(i, 1, table_item(e["name"], bold=True))
            self.table.setItem(i, 2, table_item(e["site"], color="#64748b"))
            status = "Архив" if e["archived"] else e["status"]
            self.table.setCellWidget(i, 3, badge_cell(status, STATUS_STYLE))
            self.table.setCellWidget(i, 4, badge_cell(e["risk_level"], RISK_STYLE))
            self.table.setItem(i, 5, table_item(to_display(e["last_service"])))
            self.table.setItem(i, 6, table_item(to_display(e["next_service"])))

            self.table.setItem(
                i, 7,
                table_item(str(e["prob"] * e["impact"]), bold=True)
            )
        fit_table_height(self.table)
        self.table.setVisible(bool(rows))
        self.empty.setVisible(not rows)

    def open_row(self, row, _column):
        item = self.table.item(row, 0)
        if item is not None:
            self.page.show_passport(item.data(Qt.ItemDataRole.UserRole))

    # ------------------------------------------------- импорт / экспорт
    def export_excel(self):
        try:
            self.db.require("reports.export", "Жабдықтар тізілімі")
        except ValueError as error:
            show_error(self, str(error))
            return
        rows = self.current_rows()          # только область доступа пользователя
        if not rows:
            show_error(self, "Экспорттайтын жазба жоқ.")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Excel-ге шығару", "jabdyqtar_tizilimi.xlsx", "Excel (*.xlsx)")
        if not path:
            return
        try:
            reports.export_equipment_xlsx(path, rows)
        except OSError as error:
            show_error(self, f"Файлды сақтау мүмкін болмады:\n{error}")
            return
        self.db.log_export("Жабдықтар тізілімі", len(rows))
        show_info(self, f"{len(rows)} жазба сақталды:\n{path}")

    def import_excel(self):
        path, _ = QFileDialog.getOpenFileName(self, "Импорттау", "", "Excel (*.xlsx)")
        if not path:
            return
        try:
            added, errors = reports.import_equipment_xlsx(self.db, path)
        except Exception as error:               # повреждённый или чужой файл
            show_error(self, f"Файлды оқу мүмкін болмады:\n{error}")
            return
        text = f"Қосылған жазбалар: {added}"
        if errors:
            text += f"\nӨткізілген жолдар: {len(errors)}\n\n" + "\n".join(errors[:10])
        show_info(self, text)
        self.refresh()
        self.page.changed.emit()


# ======================================================================
class PassportView(PageBase):
    """Технический паспорт: данные, телеметрия, история ТО и журнал изменений."""

    def __init__(self, db, page: RegistryPage):
        super().__init__("Техникалық паспорт")
        self.db = db
        self.page = page
        self.eid = None

        self.actions.addWidget(make_button("← Тізілімге", on_click=lambda: page.show_list()))
        if db.editable_fields():
            self.actions.addWidget(make_button(
                "Өңдеу", "primary", lambda: page.show_form(self.eid)))

        # Вторая строка действий (чтобы кнопки помещались в узком окне)
        tools = QHBoxLayout()
        tools.setSpacing(10)
        if db.can("telemetry.read"):
            tools.addWidget(make_button(
                "ЖИ диагностикасы", on_click=lambda: page.open_diagnostics.emit(self.eid)))
        if db.can("tasks.create") or db.can("tasks.request"):
            tools.addWidget(make_button(
                "Тапсырма құру" if db.can("tasks.create") else "Инженерге өтінім",
                on_click=lambda: page.create_task.emit(self.eid)))
        self.archive_button = make_button("Архивтеу", on_click=self.toggle_archive)
        self.archive_button.setVisible(db.can("equipment.archive"))
        tools.addWidget(self.archive_button)
        if db.can("equipment.delete"):
            tools.addWidget(make_button("Жою", "danger", self.delete))
        tools.addStretch()
        self.body.addLayout(tools)

        top = QHBoxLayout()
        top.setSpacing(16)
        info = Card("Негізгі мәліметтер")
        self.badges = QHBoxLayout()
        info.box.addLayout(self.badges)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(24)
        self.grid.setVerticalSpacing(10)
        info.box.addLayout(self.grid)
        self.doc_button = make_button("", "link", self.open_document)
        info.box.addWidget(self.doc_button, 0, Qt.AlignmentFlag.AlignLeft)
        info.box.addStretch()
        top.addWidget(info, 1)

        chart_card = Card("Телеметрия", "Қызыл үзік сызық — рұқсат етілген аралық шегі")
        self.chart = TelemetryChart()
        chart_card.box.addWidget(self.chart)
        top.addWidget(chart_card, 1)
        self.body.addLayout(top)

        bottom = QHBoxLayout()
        bottom.setSpacing(16)
        history = Card("Қызмет көрсету тарихы")
        self.tasks = make_table(["КҮНІ", "ЖҰМЫС ТҮРІ", "ОРЫНДАУШЫ", "КҮЙІ"], fixed={3: 150})
        history.box.addWidget(self.tasks)
        history.box.addStretch()
        bottom.addWidget(history, 1)
        journal = Card("Өзгерістер журналы")
        journal.setVisible(db.can("audit.read"))
        self.log = make_table(["УАҚЫТЫ", "МӘЛІМЕТ", "ӘРЕКЕТ", "ПАЙДАЛАНУШЫ"])
        journal.box.addWidget(self.log)
        journal.box.addStretch()
        bottom.addWidget(journal, 1)
        self.body.addLayout(bottom)
        self.body.addStretch()

    def load(self, eid):
        self.eid = eid
        e = self.db.get_equipment(eid)
        self.title_label.setText(f"{e['code']} · {e['name']}")
        self.subtitle_label.setText(f"{e['type']} · {e['site']}")
        self.archive_button.setText("Архивтен қайтару" if e["archived"] else "Архивтеу")

        from ui.widgets import clear_layout
        clear_layout(self.badges)
        self.badges.addWidget(badge("Архив" if e["archived"] else e["status"], STATUS_STYLE))
        self.badges.addWidget(badge(e["risk_level"], RISK_STYLE))
        score = e["prob"] * e["impact"]
        self.badges.addWidget(label(f"R = P × I = {e['prob']} × {e['impact']} = {score}", "Muted"))
        self.badges.addStretch()

        clear_layout(self.grid)
        fields = [
            ("Тіркеу коды", e["code"]), ("Жабдық түрі", e["type"]),
            ("Нысан / орналасуы", e["site"]), ("Өндіруші", e["manufacturer"]),
            ("Үлгісі", e["model"]), ("Сериялық нөмір", e["serial"]),
            ("Пайдалануға берілген күн", to_display(e["install_date"])),
            ("Қысымның жұмыс аралығы", format_range(e["p_min"], e["p_max"]) + " бар"),
            ("Температура аралығы", format_range(e["t_min"], e["t_max"]) + " °C"),
            ("Жауапты маман", e["responsible"]),
            ("Соңғы қызмет көрсету", to_display(e["last_service"])),
            ("Келесі қызмет көрсету", to_display(e["next_service"])),
            ("Ескерту", e["note"]),
        ]
        for i, (name, value) in enumerate(fields):
            row, col = divmod(i, 2)
            cell = QVBoxLayout()
            cell.setSpacing(1)
            cell.addWidget(label(name, "Muted"))
            cell.addWidget(label(str(value) if value not in ("", None) else "—", "Value", wrap=True))
            self.grid.addLayout(cell, row, col)

        has_doc = bool(e["doc_path"]) and os.path.exists(e["doc_path"])
        self.doc_button.setVisible(has_doc)
        if has_doc:
            self.doc_button.setText("Құжатты ашу: " + os.path.basename(e["doc_path"]))

        self.chart.plot(self.db.get_telemetry(eid), e)

        tasks = self.db.list_tasks(eid=eid)[::-1]
        self.tasks.setRowCount(len(tasks))
        for i, t in enumerate(tasks):
            self.tasks.setItem(i, 0, table_item(to_display(t["due_date"])))
            self.tasks.setItem(i, 1, table_item(t["work_type"], bold=True))
            self.tasks.setItem(i, 2, table_item(t["assignee"]))
            self.tasks.setCellWidget(i, 3, badge_cell(t["status"], TASK_STYLE))
        fit_table_height(self.tasks)

        logs = self.db.list_log(eid) if self.db.can("audit.read") else []
        self.log.setRowCount(len(logs))
        for i, entry in enumerate(logs):
            self.log.setItem(i, 0, table_item(
                to_display(entry["ts"]) + " " + entry["ts"][11:16], color="#64748b"))
            details = table_item(entry["details"])
            details.setToolTip(entry["details"])
            self.log.setItem(i, 1, details)
            self.log.setItem(i, 2, table_item(entry["action"], bold=True))
            self.log.setItem(i, 3, table_item(entry["user"]))
        fit_table_height(self.log)

    def open_document(self):
        e = self.db.get_equipment(self.eid)
        QDesktopServices.openUrl(QUrl.fromLocalFile(e["doc_path"]))

    def toggle_archive(self):
        e = self.db.get_equipment(self.eid)
        if not e["archived"] and not confirm(
                self, f"«{e['code']}» жабдығын архивке ауыстыру керек пе?\n"
                      "Жазба жойылмайды, тарихы сақталады."):
            return
        try:
            self.db.archive_equipment(self.eid, not e["archived"])
        except ValueError as error:
            show_error(self, str(error))
            return
        self.page.changed.emit()
        self.load(self.eid)

    def delete(self):
        e = self.db.get_equipment(self.eid)
        if not confirm(self, f"«{e['code']} · {e['name']}» жазбасын біржола жою керек пе?\n"
                             "Телеметрия мен тапсырмалар да жойылады. Бұл әрекетті қайтару "
                             "мүмкін емес. Тарихты сақтау үшін «Архивтеу» әрекетін қолданыңыз."):
            return
        try:
            self.db.delete_equipment(self.eid)
        except ValueError as error:
            show_error(self, str(error))
            return
        self.page.changed.emit()
        self.page.show_list()


# ======================================================================
class FormView(PageBase):
    """Форма добавления и редактирования с проверкой полей до сохранения."""

    def __init__(self, db, page: RegistryPage):
        super().__init__("Жабдықты қосу", "Негізгі мәліметтер мен техникалық паспорт деректері")
        self.db = db
        self.page = page
        self.eid = None
        self.doc_path = ""

        columns = QHBoxLayout()
        columns.setSpacing(16)

        # --- левая карточка: поля
        main = Card("Негізгі мәліметтер")
        grid = QGridLayout()
        grid.setHorizontalSpacing(20)
        grid.setVerticalSpacing(6)
        self.name = QLineEdit(placeholderText="Енгізіңіз")
        self.code = QLineEdit(placeholderText="Мысалы, P-204")
        self.type = QComboBox(editable=True)
        self.site = QComboBox(editable=True)
        self.manufacturer = QLineEdit(placeholderText="Енгізіңіз")
        self.model = QLineEdit(placeholderText="Енгізіңіз")
        self.serial = QLineEdit(placeholderText="Енгізіңіз")
        self.install_date = QLineEdit(placeholderText="КК.АА.ЖЖЖЖ")
        self.pressure = QLineEdit(placeholderText="Мысалы, 4,0–8,5")
        self.temperature = QLineEdit(placeholderText="Мысалы, 15–95")
        self.responsible = QComboBox(editable=True)
        self.next_service = QLineEdit(placeholderText="КК.АА.ЖЖЖЖ")
        self.last_service = QLineEdit(placeholderText="КК.АА.ЖЖЖЖ")
        self.status = QComboBox()
        self.status.addItems(STATUSES)
        self.prob = QSpinBox(minimum=1, maximum=5)
        self.impact = QSpinBox(minimum=1, maximum=5)
        self.risk_label = label("", "Muted")
        self.note = QPlainTextEdit(placeholderText="Қосымша ақпаратты енгізіңіз")
        self.note.setFixedHeight(70)

        def add(row, col, title, widget):
            grid.addWidget(label(title, "FieldLabel"), row * 2, col)
            grid.addWidget(widget, row * 2 + 1, col)

        add(0, 0, "Жабдық атауы *", self.name)
        add(0, 1, "Тіркеу коды *", self.code)
        add(1, 0, "Жабдық түрі *", self.type)
        add(1, 1, "Нысан / орналасуы *", self.site)
        add(2, 0, "Өндіруші", self.manufacturer)
        add(2, 1, "Үлгісі", self.model)
        add(3, 0, "Сериялық нөмір", self.serial)
        add(3, 1, "Пайдалануға берілген күн", self.install_date)
        grid.addWidget(label("Жұмыс параметрлері", "CardTitle"), 8, 0, 1, 2)
        add(5, 0, "Қысымның жұмыс аралығы, бар *", self.pressure)
        add(5, 1, "Температура аралығы, °C *", self.temperature)
        add(6, 0, "Жауапты маман", self.responsible)
        add(6, 1, "Келесі қызмет көрсету мерзімі", self.next_service)
        add(7, 0, "Соңғы қызмет көрсету күні", self.last_service)
        add(7, 1, "Күйі", self.status)
        risk_row = QHBoxLayout()
        risk_row.addWidget(label("P"))
        risk_row.addWidget(self.prob)
        risk_row.addWidget(label("I"))
        risk_row.addWidget(self.impact)
        risk_row.addWidget(self.risk_label, 1)
        risk_holder = QWidget()
        risk_holder.setLayout(risk_row)
        risk_row.setContentsMargins(0, 0, 0, 0)
        add(8, 0, "Тәуекел: ықтималдық (P) және әсер (I)", risk_holder)
        grid.addWidget(label("Ескерту", "FieldLabel"), 18, 0, 1, 2)
        grid.addWidget(self.note, 19, 0, 1, 2)
        main.box.addLayout(grid)
        columns.addWidget(main, 3)

        # --- правая колонка: документ и проверка записи
        side = QVBoxLayout()
        side.setSpacing(16)
        docs = Card("Құжаттар")
        drop = QFrame()
        drop.setObjectName("Drop")
        drop_box = QVBoxLayout(drop)
        drop_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        attach = make_button("Техникалық паспортты тіркеу", "link", self.attach_document)
        drop_box.addWidget(attach, 0, Qt.AlignmentFlag.AlignCenter)
        drop_box.addWidget(label("PDF немесе сурет, 20 МБ дейін", "Muted"), 0,
                           Qt.AlignmentFlag.AlignCenter)
        docs.box.addWidget(drop)
        self.doc_label = label("", wrap=True)
        self.doc_label.setStyleSheet(
            "background: #e7f6ee; color: #15803d; border-radius: 8px; padding: 8px; font-weight: 600;")
        docs.box.addWidget(self.doc_label)
        docs.box.addWidget(label(
            "Сақталғаннан кейін жазба журналға тіркеледі. Өңдеу тарихы сақталады.",
            "Muted", wrap=True))
        side.addWidget(docs)

        check = Card("Жазбаны тексеру")
        self.check_required = self._check_row(check, "Міндетті өрістер")
        self.check_code = self._check_row(check, "Код қайталанбайды")
        self.check_dates = self._check_row(check, "Күн пішімі")
        self.check_ranges = self._check_row(check, "Жұмыс аралықтары")
        self.errors = label("", wrap=True)
        self.errors.setStyleSheet("color: #c81e3a; font-size: 12px;")
        check.box.addWidget(self.errors)
        side.addWidget(check)
        side.addStretch()
        columns.addLayout(side, 1)
        self.body.addLayout(columns)

        # --- нижняя панель
        footer = QHBoxLayout()
        footer.addWidget(label("* Міндетті өрістер", "Muted"), 1)
        footer.addWidget(make_button("Болдырмау", on_click=self.cancel))
        self.save_button = make_button("Сақтау", "primary", self.save)
        self.save_button.setMinimumWidth(140)
        footer.addWidget(self.save_button)
        self.body.addLayout(footer)
        self.body.addStretch()

        # Проверка выполняется при каждом изменении поля
        for edit in (self.name, self.code, self.install_date, self.pressure,
                     self.temperature, self.next_service, self.last_service):
            edit.textChanged.connect(self.validate)
        self.type.editTextChanged.connect(self.validate)
        self.site.editTextChanged.connect(self.validate)
        self.prob.valueChanged.connect(self.validate)
        self.impact.valueChanged.connect(self.validate)

    @staticmethod
    def _check_row(card, title):
        row = QHBoxLayout()
        row.addWidget(label(title, "Muted"), 1)
        value = label("")
        value.setStyleSheet("font-weight: 700;")
        row.addWidget(value)
        card.box.addLayout(row)
        return value

    # -------------------------------------------------------------
    def load(self, eid=None):
        """eid=None — новая запись, иначе редактирование существующей."""
        self.eid = eid
        e = self.db.get_equipment(eid) if eid else None
        self.title_label.setText("Жабдықты өңдеу" if e else "Жабдықты қосу")

        for combo, values in ((self.type, EQUIPMENT_TYPES + [
                v for v in self.db.distinct_values("type") if v not in EQUIPMENT_TYPES]),
                              (self.site, self.db.distinct_values("site")),
                              (self.responsible, self.db.distinct_values("responsible"))):
            combo.blockSignals(True)
            combo.clear()
            combo.addItems(values)
            combo.setCurrentIndex(-1)
            combo.setEditText("")
            combo.blockSignals(False)
        self.site.setEditable(True)
        for combo in (self.type, self.site, self.responsible):
            combo.lineEdit().setPlaceholderText("Таңдаңыз немесе енгізіңіз")

        def text(field):
            return str(e[field]) if e else ""

        self.name.setText(text("name"))
        self.code.setText(text("code"))
        self.type.setEditText(text("type"))
        self.site.setEditText(text("site"))
        self.manufacturer.setText(text("manufacturer"))
        self.model.setText(text("model"))
        self.serial.setText(text("serial"))
        self.install_date.setText(to_display(e["install_date"]) if e else "")
        self.pressure.setText(format_range(e["p_min"], e["p_max"]) if e else "0,0–10,0")
        self.temperature.setText(format_range(e["t_min"], e["t_max"]) if e else "0,0–100,0")
        self.responsible.setEditText(text("responsible"))
        self.next_service.setText(to_display(e["next_service"]) if e else "")
        self.last_service.setText(to_display(e["last_service"]) if e else "")
        self.status.setCurrentText(e["status"] if e else STATUSES[0])
        self.prob.setValue(e["prob"] if e else 1)
        self.impact.setValue(e["impact"] if e else 1)
        self.note.setPlainText(text("note"))
        self.doc_path = e["doc_path"] if e else ""
        self._show_document()
        self._apply_permissions(new=e is None)
        self.validate()

    def _apply_permissions(self, new):
        """Поля, которые роль не может менять, только для чтения (проверка — в базе)."""
        allowed = (set(self._widgets()) if new and self.db.can("equipment.create")
                   else self.db.editable_fields())
        for field, widget in self._widgets().items():
            widget.setEnabled(field in allowed)
        s = self.db.session
        # Площадку можно выбрать только из своей области
        self.site.setEditable(s is None or s.all_sites)
        if not self.site.isEditable():
            current = self.site.currentText()
            self.site.clear()
            self.site.addItems(self.db.all_sites())
            self.site.setCurrentText(current)

    def _widgets(self):
        return {
            "name": self.name, "code": self.code, "type": self.type, "site": self.site,
            "manufacturer": self.manufacturer, "model": self.model, "serial": self.serial,
            "install_date": self.install_date, "p_min": self.pressure, "t_min": self.temperature,
            "responsible": self.responsible, "next_service": self.next_service,
            "last_service": self.last_service, "status": self.status, "prob": self.prob,
            "impact": self.impact, "note": self.note,
        }

    def _show_document(self):
        self.doc_label.setVisible(bool(self.doc_path))
        self.doc_label.setText("● " + os.path.basename(self.doc_path))

    def attach_document(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Техникалық паспортты тіркеу", "", "PDF немесе сурет (*.pdf *.png *.jpg *.jpeg)")
        if not path:
            return
        if os.path.getsize(path) > 20 * 1024 * 1024:
            show_error(self, "Файл көлемі 20 МБ-тан аспауы керек.")
            return
        self.doc_path = path
        self._show_document()

    @staticmethod
    def _mark(edit: QLineEdit, ok: bool):
        edit.setProperty("invalid", "false" if ok else "true")
        edit.style().unpolish(edit)
        edit.style().polish(edit)

    def validate(self) -> bool:
        """Проверяет форму, обновляет панель «Жазбаны тексеру» и кнопку «Сақтау»."""
        problems = []

        required = [self.name.text(), self.code.text(),
                    self.type.currentText(), self.site.currentText()]
        filled = sum(1 for v in required if v.strip())
        self._set_check(self.check_required, f"{filled} / 4", filled == 4)
        if filled < 4:
            problems.append("Жұлдызшамен белгіленген өрістерді толтырыңыз.")

        code = self.code.text().strip()
        code_ok = bool(code) and not self.db.code_exists(code, exclude_id=self.eid)
        self._set_check(self.check_code,
                        "Тексерілді" if code_ok else ("Енгізіңіз" if not code else "Қайталанады"),
                        code_ok)
        self._mark(self.code, code_ok or not code)
        if code and not code_ok:
            problems.append(f"«{code}» коды бұрыннан тіркелген.")

        dates_ok = True
        for edit in (self.install_date, self.next_service, self.last_service):
            ok = not edit.text().strip() or to_iso(edit.text()) is not None
            self._mark(edit, ok)
            dates_ok = dates_ok and ok
        self._set_check(self.check_dates, "КК.АА.ЖЖЖЖ" if dates_ok else "Қате", dates_ok)
        if not dates_ok:
            problems.append("Күнді КК.АА.ЖЖЖЖ пішімінде енгізіңіз (мысалы, 20.11.2026).")

        ranges_ok = True
        for edit in (self.pressure, self.temperature):
            ok = parse_range(edit.text()) is not None
            self._mark(edit, ok)
            ranges_ok = ranges_ok and ok
        self._set_check(self.check_ranges, "Дұрыс" if ranges_ok else "Қате", ranges_ok)
        if not ranges_ok:
            problems.append("Аралықты «min–max» түрінде енгізіңіз, min мәні max-тан кіші болсын.")

        score = self.prob.value() * self.impact.value()
        self.risk_label.setText(f"R = {score} · {risk_level(score)}")
        self.errors.setText("\n".join(problems))
        valid = not problems
        self.save_button.setEnabled(valid)
        return valid

    @staticmethod
    def _set_check(value_label, text, ok):
        value_label.setText(text)
        value_label.setStyleSheet(f"font-weight: 700; color: {'#15803d' if ok else '#c81e3a'};")

    def save(self):
        if not self.validate():
            return
        p_min, p_max = parse_range(self.pressure.text())
        t_min, t_max = parse_range(self.temperature.text())
        code = self.code.text().strip()
        data = {
            "code": code, "name": self.name.text(),
            "type": self.type.currentText(), "site": self.site.currentText(),
            "manufacturer": self.manufacturer.text(), "model": self.model.text(),
            "serial": self.serial.text(),
            "install_date": to_iso(self.install_date.text()) or "",
            "p_min": p_min, "p_max": p_max, "t_min": t_min, "t_max": t_max,
            "status": self.status.currentText(),
            "prob": self.prob.value(), "impact": self.impact.value(),
            "last_service": to_iso(self.last_service.text()) or "",
            "next_service": to_iso(self.next_service.text()) or "",
            "responsible": self.responsible.currentText(),
            "note": self.note.toPlainText(),
            "doc_path": self._store_document(code),
        }
        try:
            if self.eid:
                self.db.update_equipment(self.eid, data)
                eid = self.eid
            else:
                eid = self.db.add_equipment(data)
        except ValueError as error:
            show_error(self, str(error))
            return
        self.page.changed.emit()
        self.page.show_passport(eid)

    def _store_document(self, code) -> str:
        """Копирует прикреплённый файл в папку attachments рядом с программой."""
        if not self.doc_path or os.path.dirname(os.path.abspath(self.doc_path)) == ATTACH_DIR:
            return self.doc_path
        try:
            os.makedirs(ATTACH_DIR, exist_ok=True)
            safe_code = re.sub(r"[^\w\-]", "_", code)
            target = os.path.join(ATTACH_DIR, f"{safe_code}_{os.path.basename(self.doc_path)}")
            shutil.copyfile(self.doc_path, target)
            return target
        except OSError as error:
            show_error(self, f"Құжатты көшіру мүмкін болмады:\n{error}")
            return ""

    def cancel(self):
        if self.eid:
            self.page.show_passport(self.eid)
        else:
            self.page.show_list()
