"""Экран «Қызмет көрсету жоспары және есептер»: календарь, задачи ТО, отчёты."""
import calendar
from datetime import date

from PySide6.QtCore import QDate, Qt, QTime, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox, QDateEdit, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QFrame, QGridLayout, QHBoxLayout, QLineEdit, QPlainTextEdit, QSizePolicy, QSpinBox,
    QTimeEdit,
    QVBoxLayout, QWidget,
)

import reports
from database import TASK_STATUSES, to_display
from decision import LEVELS
from ui.styles import RISK_STYLE, TASK_STYLE
from ui.widgets import (
    Card, PageBase, badge, badge_cell, clear_layout, confirm, fit_table_height,
    label, make_button, make_table, show_error, show_info, table_item,
)

MONTHS = ["Қаңтар", "Ақпан", "Наурыз", "Сәуір", "Мамыр", "Маусым", "Шілде",
          "Тамыз", "Қыркүйек", "Қазан", "Қараша", "Желтоқсан"]
DAY_NAMES = ["ДҮЙСЕНБІ", "СЕЙСЕНБІ", "СӘРСЕНБІ", "БЕЙСЕНБІ", "ЖҰМА", "СЕНБІ", "ЖЕКСЕНБІ"]
WORK_TYPES = ["Жоспарлы қызмет көрсету", "Диагностика жүргізу", "Жөндеу жұмысы",
              "Жабдықты ауыстыру", "Калибрлеу", "Майлау және қарап шығу", "Тексеру"]
REPORT_TYPES = ["Қызмет көрсету журналы", "Жабдықтар тізілімі", "Тәуекел есебі"]
OVERDUE = "Кешіккен"


def display_status(task, today=None) -> str:
    """Незавершённая задача с прошедшей датой показывается как «Кешіккен»."""
    today = today or date.today().isoformat()
    if task["status"] != "Аяқталды" and task["due_date"] < today:
        return OVERDUE
    return task["status"]


# ======================================================================
class TaskDialog(QDialog):
    """Создание и редактирование задачи ТО."""

    def __init__(self, parent, db, task=None, eid=None, work_type="", due=None):
        super().__init__(parent)
        self.db = db
        self.task = task
        # Оператор без права tasks.create отправляет заявку инженеру
        self.request = not task and not db.can("tasks.create")
        self.setWindowTitle("Тапсырманы өңдеу" if task else
                            ("Инженерге өтінім" if self.request else "Тапсырма қосу"))
        self.setMinimumWidth(440)
        form = QFormLayout(self)
        form.setSpacing(10)

        self.equipment = QComboBox()
        for e in db.list_equipment(include_archived=bool(task)):
            self.equipment.addItem(f"{e['code']} · {e['name']}", e["id"])
        self.work = QComboBox(editable=True)
        self.work.addItems(WORK_TYPES)
        self.assignee = QComboBox(editable=True)
        self.assignee.addItems(db.distinct_values("responsible"))
        self.date = QDateEdit(calendarPopup=True)
        self.date.setDisplayFormat("dd.MM.yyyy")
        self.time = QTimeEdit()
        self.time.setDisplayFormat("HH:mm")
        self.priority = QComboBox()
        self.priority.addItems(LEVELS)
        self.status = QComboBox()
        self.status.addItems(TASK_STATUSES)
        self.note = QPlainTextEdit()
        self.note.setFixedHeight(64)

        if task:
            self.equipment.setCurrentIndex(self.equipment.findData(task["equipment_id"]))
            self.work.setEditText(task["work_type"])
            self.assignee.setEditText(task["assignee"])
            self.date.setDate(QDate.fromString(task["due_date"], "yyyy-MM-dd"))
            self.time.setTime(QTime.fromString(task["due_time"] or "09:00", "HH:mm"))
            self.priority.setCurrentText(task["priority"])
            self.status.setCurrentText(task["status"])
            self.note.setPlainText(task["note"])
        else:
            self.date.setDate(QDate.fromString(due, "yyyy-MM-dd") if due else QDate.currentDate())
            self.time.setTime(QTime(9, 0))
            self.work.setEditText(work_type or WORK_TYPES[0])
            if eid:
                self.equipment.setCurrentIndex(max(0, self.equipment.findData(eid)))
            self.equipment.currentIndexChanged.connect(self._prefill)
            self._prefill()

        form.addRow("Жабдық *", self.equipment)
        form.addRow("Жұмыс түрі *", self.work)
        form.addRow("Орындаушы *", self.assignee)
        form.addRow("Жоспарланған күн *", self.date)
        form.addRow("Уақыты", self.time)
        form.addRow("Басымдық", self.priority)
        if self.request:
            self.work.setEditText(work_type or "Ақауды тексеру")
            self.status.hide()
        else:
            form.addRow("Күйі", self.status)
        form.addRow("Ескерту", self.note)
        self.error = label("", wrap=True)
        self.error.setStyleSheet("color: #c81e3a;")
        form.addRow(self.error)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Сақтау")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Болдырмау")
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def _prefill(self):
        """Для новой задачи подставляет ответственного и приоритет по уровню риска."""
        eq = self.db.get_equipment(self.equipment.currentData())
        if eq is not None:
            self.assignee.setEditText(eq["responsible"])
            self.priority.setCurrentText(eq["risk_level"])

    def save(self):
        if self.equipment.currentData() is None:
            self.error.setText("Алдымен тізілімге жабдық қосыңыз.")
            return
        if not self.work.currentText().strip() or not self.assignee.currentText().strip():
            self.error.setText("Жұмыс түрі мен орындаушыны толтырыңыз.")
            return
        due = self.date.date().toString("yyyy-MM-dd")
        status = self.status.currentText()
        if not self.task and status == TASK_STATUSES[0] and due < date.today().isoformat():
            self.error.setText("Жаңа жоспарланған тапсырманың күні өткен күн бола алмайды.")
            return
        data = {
            "equipment_id": self.equipment.currentData(),
            "work_type": self.work.currentText(),
            "assignee": self.assignee.currentText(),
            "due_date": due,
            "due_time": self.time.time().toString("HH:mm"),
            "priority": self.priority.currentText(),
            "status": status,
            "note": self.note.toPlainText(),
            "completed_at": self.task["completed_at"] if self.task else "",
            "kind": "request" if self.request else "maintenance",
        }
        try:
            if self.task:
                # Статус меняем отдельным шагом, чтобы переход попал в журнал
                self.db.update_task(self.task["id"], {**data, "status": self.task["status"]})
                if status != self.task["status"]:
                    self.db.set_task_status(self.task["id"], status)
            else:
                tid = self.db.add_task({**data, "status": TASK_STATUSES[0]})
                if status != TASK_STATUSES[0] and not self.request:
                    self.db.set_task_status(tid, status)
        except ValueError as error:
            self.error.setText(str(error))
            return
        self.accept()


# ======================================================================
class EmailReportDialog(QDialog):
    """Форма отправки отчёта: адрес получателя, тема, текст и формат файла."""

    def __init__(self, parent, title, default_to=""):
        super().__init__(parent)
        self.setWindowTitle("Есепті поштаға жіберу")
        self.setMinimumWidth(460)
        form = QFormLayout(self)
        form.setSpacing(10)
        self.to = QLineEdit(default_to, placeholderText="name@mail.kz")
        self.subject = QLineEdit(f"InfraWatch AI 360 — {title}")
        self.body = QPlainTextEdit(f"Сәлеметсіз бе!\n\n«{title}» есебі қоса беріліп отыр.")
        self.body.setFixedHeight(90)
        self.fmt = QComboBox()
        self.fmt.addItem("PDF", "pdf")
        self.fmt.addItem("Excel (.xlsx)", "xlsx")
        form.addRow("Алушы *", self.to)
        form.addRow("Тақырып", self.subject)
        form.addRow("Хат мәтіні", self.body)
        form.addRow("Файл пішімі", self.fmt)
        self.error = label("", wrap=True)
        self.error.setStyleSheet("color: #c81e3a;")
        form.addRow(self.error)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Жіберу")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Болдырмау")
        buttons.accepted.connect(self.check)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def check(self):
        import mailer
        if not mailer.valid_email(self.to.text()):
            self.error.setText("Алушының поштасы қате (мысалы, name@mail.kz).")
            return
        self.accept()


# ======================================================================
class DayCell(QFrame):
    """Ячейка календаря: число и задачи этого дня."""

    clicked = Signal(str)

    def __init__(self, iso, day, tasks, is_today):
        super().__init__()
        self.iso = iso
        self.setObjectName("DayToday" if is_today else "DayCell")
        self.setMinimumHeight(84)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Осы күнге тапсырма қосу үшін басыңыз")
        box = QVBoxLayout(self)
        box.setContentsMargins(6, 4, 6, 4)
        box.setSpacing(3)
        box.addWidget(label(str(day), "Muted"))
        for task in tasks[:2]:
            bg, fg = RISK_STYLE.get(task["priority"], ("#eceff4", "#475569"))
            if task["status"] == "Аяқталды":
                bg, fg = TASK_STYLE["Аяқталды"]
            chip = label(f"{task['code']} · {task['work_type']}")
            chip.setToolTip(f"{task['code']} · {task['work_type']}\n{task['due_time']} · "
                            f"{task['assignee']} · {display_status(task)}")
            chip.setStyleSheet(f"background: {bg}; color: {fg}; border-radius: 4px; "
                               "padding: 2px 4px; font-size: 10px; font-weight: 700;")
            # Длинный текст обрезается, а не растягивает столбец календаря
            chip.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            box.addWidget(chip)
        if len(tasks) > 2:
            box.addWidget(label(f"+{len(tasks) - 2} тағы", "Muted"))
        box.addStretch()

    def mousePressEvent(self, event):
        self.clicked.emit(self.iso)


# ======================================================================
class PlannerPage(PageBase):
    changed = Signal()

    def __init__(self, db):
        super().__init__("Қызмет көрсету жоспары және есептер",
                         "Жұмыс мерзімін, орындаушыны және орындалу күйін бақылау")
        self.db = db
        today = date.today()
        self.year, self.month = today.year, today.month
        if db.can("tasks.create") or db.can("tasks.request"):
            self.actions.addWidget(make_button(
                "+ Тапсырма қосу" if db.can("tasks.create") else "+ Инженерге өтінім",
                "primary", lambda: self.open_task_dialog()))

        top = QHBoxLayout()
        top.setSpacing(16)

        # --- календарь
        cal = Card()
        head = QHBoxLayout()
        self.month_label = label("", "CardTitle")
        head.addWidget(self.month_label, 1)
        head.addWidget(make_button("‹", "small", lambda: self.shift_month(-1)))
        head.addWidget(make_button("Бүгін", "small", self.go_today))
        head.addWidget(make_button("›", "small", lambda: self.shift_month(1)))
        cal.box.addLayout(head)
        self.grid = QGridLayout()
        self.grid.setSpacing(6)
        cal.box.addLayout(self.grid)
        cal.box.addStretch()
        top.addWidget(cal, 5)

        # --- ближайшие задачи и отчёты
        side = QVBoxLayout()
        side.setSpacing(16)
        upcoming = Card("Алдағы тапсырмалар")
        self.upcoming = QVBoxLayout()
        self.upcoming.setSpacing(8)
        upcoming.box.addLayout(self.upcoming)
        side.addWidget(upcoming)

        rep = Card("Есептер", "Экспортта төмендегі кестенің күй сүзгісі де ескеріледі.")
        rep.box.addWidget(label("Кезең", "FieldLabel"))
        period = QHBoxLayout()
        self.report_month = QComboBox()
        self.report_month.addItems(MONTHS)
        self.report_month.setCurrentIndex(today.month - 1)
        self.report_year = QSpinBox(minimum=2000, maximum=2100)
        self.report_year.setValue(today.year)
        period.addWidget(self.report_month, 2)
        period.addWidget(self.report_year, 1)
        rep.box.addLayout(period)
        rep.box.addWidget(label("Есеп түрі", "FieldLabel"))
        self.report_type = QComboBox()
        self.report_type.addItems(REPORT_TYPES)
        rep.box.addWidget(self.report_type)
        buttons = QHBoxLayout()
        buttons.addWidget(make_button("PDF жүктеу", on_click=lambda: self.export("pdf")))
        buttons.addWidget(make_button("Excel жүктеу", "primary", lambda: self.export("xlsx")))
        rep.box.addLayout(buttons)
        self.mail_button = make_button("✉  Есепті поштаға жіберу", on_click=self.email_report)
        self.mail_button.setVisible(db.can("reports.export"))
        rep.box.addWidget(self.mail_button)
        rep.setVisible(db.can("reports.read"))
        for i in range(buttons.count()):
            buttons.itemAt(i).widget().setVisible(db.can("reports.export"))
        side.addWidget(rep)
        side.addStretch()
        top.addLayout(side, 2)
        self.body.addLayout(top)

        # --- таблица всех задач
        tasks = Card()
        head = QHBoxLayout()
        head.addWidget(label("Тапсырмалар тізімі", "CardTitle"), 1)
        self.status_filter = QComboBox()
        self.status_filter.addItem("Күйі: барлығы", "")
        for status in TASK_STATUSES + [OVERDUE]:
            self.status_filter.addItem(status, status)
        self.status_filter.currentIndexChanged.connect(self.refresh_table)
        head.addWidget(self.status_filter)
        tasks.box.addLayout(head)
        self.table = make_table(
            ["КҮНІ", "ЖҰМЫС ТҮРІ", "ЖАБДЫҚ", "ОРЫНДАУШЫ", "БАСЫМДЫҚ", "КҮЙІ", "ӘРЕКЕТ"],
            fixed={4: 120, 5: 150, 6: 200})
        tasks.box.addWidget(self.table)
        self.empty = label("Тапсырмалар жоқ", "Muted")
        tasks.box.addWidget(self.empty)
        self.body.addWidget(tasks)
        self.body.addStretch()

    # -------------------------------------------------------- обновление
    def refresh(self):
        self.refresh_calendar()
        self.refresh_upcoming()
        self.refresh_table()

    def shift_month(self, delta):
        index = self.year * 12 + (self.month - 1) + delta
        self.year, self.month = divmod(index, 12)
        self.month += 1
        self.refresh_calendar()

    def go_today(self):
        today = date.today()
        self.year, self.month = today.year, today.month
        self.refresh_calendar()

    def refresh_calendar(self):
        self.month_label.setText(f"{MONTHS[self.month - 1]} {self.year}")
        clear_layout(self.grid)
        first = date(self.year, self.month, 1).isoformat()
        last = date(self.year, self.month,
                    calendar.monthrange(self.year, self.month)[1]).isoformat()
        by_day = {}
        for task in self.db.list_tasks(date_from=first, date_to=last):
            by_day.setdefault(task["due_date"], []).append(task)

        for col, name in enumerate(DAY_NAMES):
            head = label(name, "Section")
            head.setAlignment(Qt.AlignmentFlag.AlignCenter)
            head.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            self.grid.addWidget(head, 0, col)
            self.grid.setColumnStretch(col, 1)
        today = date.today().isoformat()
        for row, week in enumerate(calendar.monthcalendar(self.year, self.month), start=1):
            for col, day in enumerate(week):
                if day == 0:
                    self.grid.addWidget(QWidget(), row, col)
                    continue
                iso = date(self.year, self.month, day).isoformat()
                cell = DayCell(iso, day, by_day.get(iso, []), iso == today)
                if self.db.can("tasks.create") or self.db.can("tasks.request"):
                    cell.clicked.connect(lambda due: self.open_task_dialog(due=due))
                self.grid.addWidget(cell, row, col)

    def refresh_upcoming(self):
        clear_layout(self.upcoming)
        pending = [t for t in self.db.list_tasks() if t["status"] != "Аяқталды"][:5]
        if not pending:
            self.upcoming.addWidget(label("Ашық тапсырмалар жоқ", "Muted"))
        for task in pending:
            row = QFrame()
            row.setObjectName("Row")
            box = QVBoxLayout(row)
            box.setContentsMargins(10, 8, 10, 8)
            box.setSpacing(2)
            head = QHBoxLayout()
            head.addWidget(badge(task["priority"], RISK_STYLE))
            code = label(task["code"])
            code.setStyleSheet("font-weight: 700;")
            code.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            head.addWidget(code, 1)
            status = display_status(task)
            when = label(to_display(task["due_date"])[:5], "Muted")
            if status == OVERDUE:
                when.setText(when.text() + " · кешікті")
                when.setStyleSheet("color: #c81e3a; font-size: 12px; font-weight: 700;")
            head.addWidget(when)
            box.addLayout(head)
            box.addWidget(label(f"{task['work_type']} · {task['assignee']}", "Muted", wrap=True))
            self.upcoming.addWidget(row)

    def filtered_tasks(self, date_from="", date_to=""):
        """Задачи с учётом фильтра статуса на экране."""
        wanted = self.status_filter.currentData()
        tasks = self.db.list_tasks(date_from=date_from, date_to=date_to)
        return [t for t in tasks if not wanted or display_status(t) == wanted]

    def refresh_table(self):
        tasks = self.filtered_tasks()
        self.table.setRowCount(len(tasks))
        for i, t in enumerate(tasks):
            self.table.setItem(i, 0, table_item(f"{to_display(t['due_date'])}  {t['due_time']}"))
            prefix = "Өтінім · " if t["kind"] == "request" else ""
            work = table_item(prefix + t["work_type"], bold=True)
            work.setToolTip(t["work_type"] + (f"\n{t['note']}" if t["note"] else ""))
            self.table.setItem(i, 1, work)
            self.table.setItem(i, 2, table_item(f"{t['code']} · {t['equipment_name']}"))
            self.table.setItem(i, 3, table_item(t["assignee"]))
            self.table.setCellWidget(i, 4, badge_cell(t["priority"], RISK_STYLE))
            self.table.setCellWidget(i, 5, badge_cell(display_status(t), TASK_STYLE))
            self.table.setCellWidget(i, 6, self._action_cell(t))
        fit_table_height(self.table)
        self.table.setVisible(bool(tasks))
        self.empty.setVisible(not tasks)

    def _action_cell(self, task):
        holder = QWidget()
        box = QHBoxLayout(holder)
        box.setContentsMargins(4, 0, 4, 0)
        box.setSpacing(4)
        tid = task["id"]
        can = self.db.can
        if task["status"] == "Жоспарланған" and can("tasks.complete"):
            box.addWidget(make_button(
                "Бастау", "small", lambda: self.set_status(tid, "Орындалуда")))
        elif task["status"] == "Орындалуда" and can("tasks.complete"):
            box.addWidget(make_button(
                "Аяқтау", "small", lambda: self.set_status(tid, "Аяқталды")))
        if can("tasks.edit"):
            box.addWidget(make_button("Өңдеу", "link", lambda: self.edit_task(tid)))
        if can("tasks.delete"):
            box.addWidget(make_button("Жою", "link", lambda: self.delete_task(tid)))
        box.addStretch()
        return holder

    # ----------------------------------------------------------- действия
    def open_task_dialog(self, eid=None, work_type="", due=None):
        dialog = TaskDialog(self, self.db, eid=eid, work_type=work_type, due=due)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._after_change()

    def edit_task(self, tid):
        dialog = TaskDialog(self, self.db, task=self.db.get_task(tid))
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._after_change()

    def set_status(self, tid, status):
        try:
            self.db.set_task_status(tid, status)
        except ValueError as error:
            show_error(self, str(error))
        self._after_change()

    def delete_task(self, tid):
        task = self.db.get_task(tid)
        if confirm(self, f"«{task['work_type']}» тапсырмасын жою керек пе?"):
            try:
                self.db.delete_task(tid)
            except ValueError as error:
                show_error(self, str(error))
            self._after_change()

    def _after_change(self):
        self.refresh()
        self.changed.emit()

    # -------------------------------------------------------------- отчёты
    def build_report(self):
        """Возвращает (заголовок, подзаголовок, шапку, строки, сводку) выбранного отчёта."""
        year, month = self.report_year.value(), self.report_month.currentIndex() + 1
        period = f"{year} жылғы {MONTHS[month - 1].lower()}"
        kind = self.report_type.currentText()

        if kind == REPORT_TYPES[0]:                      # журнал ТО за период
            first = date(year, month, 1).isoformat()
            last = date(year, month, calendar.monthrange(year, month)[1]).isoformat()
            tasks = self.filtered_tasks(first, last)
            statuses = [display_status(t) for t in tasks]
            headers = ["Күні", "Код", "Жабдық", "Жұмыс түрі", "Орындаушы", "Басымдық", "Күйі"]
            rows = [[to_display(t["due_date"]), t["code"], t["equipment_name"], t["work_type"],
                     t["assignee"], t["priority"], s] for t, s in zip(tasks, statuses)]
            summary = [
                f"Барлығы: {len(tasks)} · Жоспарланған: {statuses.count('Жоспарланған')} · "
                f"Орындалуда: {statuses.count('Орындалуда')} · "
                f"Аяқталды: {statuses.count('Аяқталды')} · Кешіккен: {statuses.count(OVERDUE)}"]
            wanted = self.status_filter.currentData()
            if wanted:
                summary.append(f"Сүзгі: күйі — {wanted}")
            return kind, "Кезең: " + period, headers, rows, summary

        equipment = self.db.list_equipment()
        today = "Күні: " + date.today().strftime("%d.%m.%Y")
        if kind == REPORT_TYPES[1]:                      # реестр оборудования
            headers = ["Код", "Жабдық", "Түрі", "Нысан", "Күйі", "Қауіп", "Соңғы ТО",
                       "Келесі ТО", "Жауапты"]
            rows = [[e["code"], e["name"], e["type"], e["site"], e["status"], e["risk_level"],
                     to_display(e["last_service"]), to_display(e["next_service"]),
                     e["responsible"]] for e in equipment]
            return kind, today, headers, rows, [f"Жабдық саны: {len(equipment)}"]

        # отчёт по рискам: сортировка по убыванию R = P × I
        ranked = sorted(equipment, key=lambda e: -e["prob"] * e["impact"])
        headers = ["Код", "Жабдық", "Нысан", "P", "I", "R = P × I", "Деңгей", "Келесі ТО"]
        rows = [[e["code"], e["name"], e["site"], e["prob"], e["impact"],
                 e["prob"] * e["impact"], e["risk_level"], to_display(e["next_service"])]
                for e in ranked]
        summary = [" · ".join(
            f"{level}: {sum(1 for e in equipment if e['risk_level'] == level)}"
            for level in LEVELS)]
        return kind, today, headers, rows, summary

    def email_report(self):
        """Формирует выбранный отчёт во временный файл и отправляет его на почту."""
        import os
        import tempfile
        try:
            self.db.require("reports.export", "email")
        except ValueError as error:
            show_error(self, str(error))
            return
        title, subtitle, headers, rows, summary = self.build_report()
        dialog = EmailReportDialog(self, title, self.db.get_profile()["email"] or "")
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        ext = dialog.fmt.currentData()
        with tempfile.TemporaryDirectory() as folder:
            names = dict(zip(REPORT_TYPES, ("qyzmet_jurnaly", "jabdyqtar_tizilimi",
                                            "tauekel_esebi")))
            path = os.path.join(folder, f"{names[title]}.{ext}")
            try:
                if ext == "pdf":
                    reports.export_table_pdf(path, title, subtitle, headers, rows, summary)
                else:
                    reports.export_table_xlsx(path, title, subtitle, headers, rows, summary)
                self.db.send_report_email(
                    dialog.to.text(), dialog.subject.text(), dialog.body.toPlainText(), path)
            except (ValueError, OSError, RuntimeError) as error:
                show_error(self, str(error))
                return
        show_info(self, f"Есеп жіберілді: {dialog.to.text().strip()}")

    def export(self, extension):
        try:
            self.db.require("reports.export", self.report_type.currentText())
        except ValueError as error:
            show_error(self, str(error))
            return
        title, subtitle, headers, rows, summary = self.build_report()
        names = dict(zip(REPORT_TYPES, ("qyzmet_jurnaly", "jabdyqtar_tizilimi", "tauekel_esebi")))
        default = (f"{names[title]}_{self.report_year.value()}_"
                   f"{self.report_month.currentIndex() + 1:02d}.{extension}")
        mask = "PDF (*.pdf)" if extension == "pdf" else "Excel (*.xlsx)"
        path, _ = QFileDialog.getSaveFileName(self, "Есепті сақтау", default, mask)
        if not path:
            return
        try:
            if extension == "pdf":
                reports.export_table_pdf(path, title, subtitle, headers, rows, summary)
            else:
                reports.export_table_xlsx(path, title, subtitle, headers, rows, summary)
        except (OSError, RuntimeError) as error:
            show_error(self, f"Есепті сақтау мүмкін болмады:\n{error}")
            return
        self.db.log_export(f"{title} ({extension})", len(rows))
        if confirm(self, f"Есеп сақталды ({len(rows)} жол):\n{path}\n\nФайлды ашу керек пе?",
                   "Есеп дайын"):
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
