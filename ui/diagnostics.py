"""Экран «ЖИ диагностикасы және тәуекелдер орталығы».

Телеметрия → анализ ИИ → матрица рисков R = P × I → TOPSIS → задача ТО.
"""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
    QFormLayout, QGridLayout, QHBoxLayout, QHeaderView, QPushButton, QSlider,
    QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from ai_engine import FEATURE_LABELS, FEATURES
from database import PROFILES, to_display
from decision import (
    ALTERNATIVES, CRITERIA, DEFAULT_WEIGHTS, LEVELS, build_matrix, risk_level,
    risk_score, topsis,
)
from ui.styles import PRIMARY, RISK_COLOR, RISK_STYLE
from ui.widgets import (
    BarRow, Card, PageBase, StatCard, TelemetryChart, badge, badge_cell,
    clear_layout, confirm, fit_table_height, fmt, label, make_button, make_table,
    show_error, show_info, table_item,
)

ALT_COLORS = [PRIMARY, "#d9730d", "#7c8aa5"]
# Короткие заголовки столбцов матрицы TOPSIS (полные названия — в подсказке)
MATRIX_HEADERS = ["Құны, млн ₸", "Тоқтау, сағ", "Тәуекел ↓, %", "Ресурс ↑, ай"]
WORK_TYPES = {"Диагностика": "Диагностика жүргізу", "Жөндеу": "Жөндеу жұмысы",
              "Ауыстыру": "Жабдықты ауыстыру"}


class MeasurementDialog(QDialog):
    """Ручной ввод нового измерения телеметрии."""

    def __init__(self, parent, eq):
        super().__init__(parent)
        self.setWindowTitle(f"Өлшем қосу · {eq['code']}")
        form = QFormLayout(self)
        self.pressure = QDoubleSpinBox(minimum=-1000, maximum=10000, decimals=2)
        self.pressure.setValue((eq["p_min"] + eq["p_max"]) / 2)
        self.temperature = QDoubleSpinBox(minimum=-273, maximum=5000, decimals=1)
        self.temperature.setValue((eq["t_min"] + eq["t_max"]) / 2)
        form.addRow(f"Қысым, бар (қалыпты {fmt(eq['p_min'])}–{fmt(eq['p_max'])})", self.pressure)
        form.addRow(f"Температура, °C (қалыпты {fmt(eq['t_min'])}–{fmt(eq['t_max'])})",
                    self.temperature)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Сақтау")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Болдырмау")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)


class DiagnosticsPage(PageBase):
    create_task = Signal(int, str)     # оборудование и вид работ
    open_equipment = Signal(int)
    changed = Signal()

    def __init__(self, db, ai):
        super().__init__("ЖИ диагностикасы және тәуекелдер орталығы",
                         "Аномалияларды қарап, тәуекелге сай әрекетті таңдаңыз")
        self.db = db
        self.ai = ai
        self.eid = None
        self.result = None           # последний результат ИИ
        self.topsis_result = None

        self._build_stats()
        self._build_selector()
        self._build_anomalies_and_chart()
        self._build_ai_card()
        self._build_risk_and_topsis()
        self.body.addStretch()

    # ------------------------------------------------------ построение
    def _build_stats(self):
        row = QHBoxLayout()
        row.setSpacing(16)
        self.card_anomalies = StatCard("Белсенді ауытқу")
        self.card_high = StatCard("Жоғары тәуекел", "#d13447")
        self.card_accuracy = StatCard("Үлгінің дәлдігі", "#15865c")
        for card in (self.card_anomalies, self.card_high, self.card_accuracy):
            row.addWidget(card)
        self.body.addLayout(row)

    def _build_selector(self):
        card = Card()
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(label("Жабдық:", "FieldLabel"))
        self.selector = QComboBox()
        self.selector.setMinimumWidth(220)
        self.selector.currentIndexChanged.connect(self._on_selected)
        row.addWidget(self.selector)
        run = make_button("ЖИ талдауын іске қосу", "primary", self.run_analysis)
        run.setVisible(self.db.can("diagnostics.run"))
        row.addWidget(run)

        history = make_button(
            "ЖИ талдау тарихы",
            on_click=self.show_ai_history
        )
        history.setVisible(self.db.can("telemetry.read"))
        row.addWidget(history)
        measure = make_button("Өлшем қосу", on_click=self.add_measurement)
        measure.setVisible(self.db.can("telemetry.add"))
        row.addWidget(measure)
        row.addWidget(make_button("Паспорт", on_click=self._open_passport))
        row.addStretch()
        card.box.addLayout(row)

        test = QHBoxLayout()
        test.setSpacing(10)
        test.addWidget(label("ЖИ сынағы:", "FieldLabel"))
        self.scenario = QComboBox()
        for key, title in PROFILES.items():
            self.scenario.addItem(title, key)
        test.addWidget(self.scenario)
        test.addWidget(make_button("Сценарийді жүктеу", on_click=self.load_scenario))
        test.addWidget(label(
            "Таңдалған жабдықтың телеметриясын сынақ қатарымен алмастырады.", "Muted"), 1)
        if self.db.can("telemetry.replace"):
            card.box.addLayout(test)
        else:
            for i in range(test.count()):
                test.itemAt(i).widget().hide()
        self.body.addWidget(card)

    def _build_anomalies_and_chart(self):
        row = QHBoxLayout()
        row.setSpacing(16)
        card = Card("Соңғы ауытқулар", "Жолды бассаңыз, сол жабдық таңдалады")
        self.anomalies = make_table(["УАҚЫТ", "КОД", "БЕЛГІ", "ӨЗГЕРІС", "ҚАУІП"], stretch_column=2,
                                    fixed={4: 120})
        self.anomalies.cellClicked.connect(self._anomaly_clicked)
        card.box.addWidget(self.anomalies)
        card.box.addStretch()
        row.addWidget(card, 1)

        self.chart_card = Card("Телеметрия", "Қызыл нүктелер — ЖИ белгілеген күмәнді өлшемдер")
        self.chart = TelemetryChart()
        self.chart_card.box.addWidget(self.chart)
        row.addWidget(self.chart_card, 1)
        self.body.addLayout(row)

    def _build_ai_card(self):
        card = Card("ЖИ қорытындысы")
        head = QHBoxLayout()
        self.ai_badge = QHBoxLayout()
        head.addLayout(self.ai_badge)
        self.ai_summary = label("", wrap=True)
        self.ai_summary.setStyleSheet("font-weight: 600;")
        head.addWidget(self.ai_summary, 1)
        self.apply_button = make_button("ЖИ бағасын қолдану", on_click=self.apply_ai_score)
        head.addWidget(self.apply_button)
        card.box.addLayout(head)

        columns = QHBoxLayout()
        columns.setSpacing(24)
        left = QVBoxLayout()
        left.addWidget(label("Күй класының ықтималдығы", "FieldLabel"))
        self.proba_bars = {}
        for level in LEVELS:
            self.proba_bars[level] = BarRow(level, RISK_COLOR[level], label_width=80)
            left.addWidget(self.proba_bars[level])
        self.forecast = label("", "Sub", wrap=True)
        left.addWidget(label("Болжам", "FieldLabel"))
        left.addWidget(self.forecast)
        left.addStretch()
        columns.addLayout(left, 1)

        right = QVBoxLayout()
        right.addWidget(label("Ұсыныс қандай деректерге негізделген", "FieldLabel"))
        self.explanation = label("", "Sub", wrap=True)
        right.addWidget(self.explanation)
        self.limitations = label("", "Muted", wrap=True)
        right.addWidget(self.limitations)
        right.addStretch()
        columns.addLayout(right, 2)
        card.box.addLayout(columns)
        self.body.addWidget(card)

    def _build_risk_and_topsis(self):
        row = QHBoxLayout()
        row.setSpacing(16)

        # --- матрица рисков 5×5
        risk = Card("Тәуекел матрицасы · R = P × I",
                    "Ұяшықтағы сан — сол деңгейдегі жабдық саны. Ұяшықты басып, P мен I мәнін таңдаңыз.")
        grid = QGridLayout()
        grid.setSpacing(6)
        self.cells = {}
        for r, impact in enumerate(range(5, 0, -1)):
            axis = label(f"I = {impact}", "Muted")
            grid.addWidget(axis, r, 0)
            for prob in range(1, 6):
                cell = QPushButton()
                cell.setMinimumSize(58, 40)
                cell.setCursor(Qt.CursorShape.PointingHandCursor)
                cell.clicked.connect(lambda _=False, p=prob, i=impact: self._cell_clicked(p, i))
                grid.addWidget(cell, r, prob)
                self.cells[(prob, impact)] = cell
        for prob in range(1, 6):
            grid.addWidget(label(f"P = {prob}", "Muted"), 5, prob, Qt.AlignmentFlag.AlignCenter)
        risk.box.addLayout(grid)
        risk.box.addWidget(label("Әсер ету (I) ↑      Ықтималдық (P) →      1 · сирек, 5 · жиі",
                                 "Muted"))

        controls = QHBoxLayout()
        controls.addWidget(label("P"))
        self.prob = QSpinBox(minimum=1, maximum=5)
        controls.addWidget(self.prob)
        controls.addWidget(label("I"))
        self.impact = QSpinBox(minimum=1, maximum=5)
        controls.addWidget(self.impact)
        self.prob.valueChanged.connect(self._update_matrix)
        self.impact.valueChanged.connect(self._update_matrix)
        self.risk_result = label("")
        self.risk_result.setStyleSheet("font-weight: 700; font-size: 14px;")
        controls.addWidget(self.risk_result, 1)
        risk.box.addLayout(controls)
        self.cell_list = label("", "Muted", wrap=True)
        risk.box.addWidget(self.cell_list)
        save = make_button("Бағаны сақтау", "primary", self.save_risk)
        save.setVisible(self.db.can("risk.edit"))
        risk.box.addWidget(save, 0, Qt.AlignmentFlag.AlignLeft)
        risk.box.addStretch()
        row.addWidget(risk, 1)

        # --- TOPSIS
        card = Card("TOPSIS бойынша баламалар",
                    "Салмақтарды жылжытыңыз немесе кестедегі мәндерді өзгертіңіз — "
                    "рейтинг бірден қайта есептеледі.")
        self.sliders, self.weight_labels = [], []
        weights = QGridLayout()
        weights.setVerticalSpacing(4)
        for i, (name, benefit) in enumerate(CRITERIA):
            weights.addWidget(label(f"{name} ({'max' if benefit else 'min'})"), i, 0)
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setRange(0, 100)
            slider.setValue(int(DEFAULT_WEIGHTS[i] * 100))
            slider.valueChanged.connect(self.recalculate_topsis)
            value = label("")
            value.setFixedWidth(44)
            value.setStyleSheet("font-weight: 700;")
            weights.addWidget(slider, i, 1)
            weights.addWidget(value, i, 2)
            self.sliders.append(slider)
            self.weight_labels.append(value)
        weights.setColumnStretch(1, 1)
        card.box.addLayout(weights)

        self.matrix = QTableWidget(len(ALTERNATIVES), len(CRITERIA))
        self.matrix.setHorizontalHeaderLabels(MATRIX_HEADERS)
        for column, (name, _) in enumerate(CRITERIA):
            self.matrix.horizontalHeaderItem(column).setToolTip(name)
        self.matrix.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.matrix.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.matrix.setVerticalHeaderLabels(ALTERNATIVES)
        self.matrix.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.matrix.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.matrix.setFixedHeight(self.matrix.horizontalHeader().sizeHint().height() + 3 * 42 + 6)
        self.matrix.verticalHeader().setDefaultSectionSize(42)
        self.matrix.itemChanged.connect(self.recalculate_topsis)
        card.box.addWidget(self.matrix)

        self.alt_bars = []
        for name, color in zip(ALTERNATIVES, ALT_COLORS):
            bar = BarRow(name, color)
            self.alt_bars.append(bar)
            card.box.addWidget(bar)
        self.topsis_text = label("", "Sub", wrap=True)
        card.box.addWidget(self.topsis_text)
        self.topsis_error = label("", wrap=True)
        self.topsis_error.setStyleSheet("color: #c81e3a;")
        card.box.addWidget(self.topsis_error)
        buttons = QHBoxLayout()
        buttons.addWidget(make_button("Бастапқы мәндер", on_click=self.reset_topsis))
        buttons.addStretch()
        self.task_button = make_button("Қызмет тапсырмасын құру", "primary", self.make_task)
        self.task_button.setVisible(self.db.can("tasks.create"))
        buttons.addWidget(self.task_button)
        card.box.addLayout(buttons)
        card.box.addStretch()
        row.addWidget(card, 1)
        self.body.addLayout(row)

    # -------------------------------------------------------- обновление
    def refresh(self):
        equipment = self.db.list_equipment()
        self.card_anomalies.set(self.db.count_recent_anomalies(24), "соңғы тәулікте")
        high = sum(1 for e in equipment if e["risk_level"] in ("Жоғары", "Сыни"))
        self.card_high.set(high, "инженер тексеруі қажет")
        self.card_accuracy.set(
            fmt(self.ai.accuracy * 100) + " %",
            f"сынақ жиынында ({self.ai.test_size} қатар)")

        self.selector.blockSignals(True)
        self.selector.clear()
        for e in equipment:
            self.selector.addItem(f"{e['code']} · {e['name']}", e["id"])
        index = self.selector.findData(self.eid)
        self.selector.setCurrentIndex(index if index >= 0 else 0)
        self.selector.blockSignals(False)
        self.eid = self.selector.currentData()

        anomalies = self.db.list_anomalies(limit=6)
        self.anomalies.setRowCount(len(anomalies))
        for i, a in enumerate(anomalies):
            self.anomalies.setItem(i, 0, table_item(
                a["ts"][11:16] + "  " + to_display(a["ts"])[:5], color="#64748b",
                data=a["equipment_id"]))
            self.anomalies.setItem(i, 1, table_item(a["code"], bold=True, color=PRIMARY))
            self.anomalies.setItem(i, 2, table_item(a["sign"]))
            self.anomalies.setItem(i, 3, table_item(a["change"], bold=True))
            self.anomalies.setCellWidget(i, 4, badge_cell(a["level"], RISK_STYLE))
        fit_table_height(self.anomalies)
        self._analyze()

    def select_equipment(self, eid):
        """Вызывается при переходе из паспорта или панели мониторинга."""
        self.eid = eid
        self.refresh()

    def _on_selected(self):
        self.eid = self.selector.currentData()
        self._analyze()

    def _anomaly_clicked(self, row, _column):
        item = self.anomalies.item(row, 0)
        index = self.selector.findData(item.data(Qt.ItemDataRole.UserRole))
        if index >= 0:
            self.selector.setCurrentIndex(index)

    def _open_passport(self):
        if self.eid:
            self.open_equipment.emit(self.eid)

    def _equipment(self):
        return self.db.get_equipment(self.eid) if self.eid else None

    # ---------------------------------------------------------------- ИИ
    def _analyze(self):
        """Запускает модель для выбранного оборудования и показывает результат."""
        eq = self._equipment()
        clear_layout(self.ai_badge)
        if eq is None:
            self.result = None
            self.chart.plot([], None)
            self.ai_summary.setText("Тізілімде жабдық жоқ.")
            self.apply_button.setEnabled(False)
            self.task_button.setEnabled(False)
            return

        rows = self.db.get_telemetry(eq["id"])
        self.result = self.ai.analyze(eq, rows)
        res = self.result
        self.chart_card.title_label.setText(f"Телеметрия · {eq['code']}")
        self.chart.plot(rows, eq, res.get("anomaly_idx", ()))
        self.task_button.setEnabled(True)

        if not res["ok"]:
            self.ai_summary.setText(res["message"])
            self.apply_button.setEnabled(False)
            for level in LEVELS:
                self.proba_bars[level].set(0, 1, "—")
            self.forecast.setText("—")
            self.explanation.setText("—")
            self.limitations.setText("")
            proba = [1.0, 0.0, 0.0, 0.0]
        else:
            self.ai_badge.addWidget(badge(res["level"], RISK_STYLE))
            self.ai_summary.setText(
                f"{res['recommendation']}  Талданған өлшемдер: {res['n']}, "
                f"шектен тыс: {res['out_count']}, күмәнді нүктелер: {len(res['anomaly_idx'])}.")
            self.apply_button.setEnabled(self.db.can("risk.edit"))
            self.apply_button.setText(f"ЖИ бағасын қолдану (P = {res['prob_score']})")
            for level, p in zip(LEVELS, res["proba"]):
                self.proba_bars[level].set(p, 1.0, fmt(p * 100, 0) + " %")
            self.forecast.setText("\n".join(res["forecast"]))
            self.explanation.setText("\n".join("• " + line for line in res["explanation"]))
            self.limitations.setText(res["limitations"])
            proba = res["proba"]

        # Текущая оценка риска из базы данных
        self.prob.blockSignals(True)
        self.impact.blockSignals(True)
        self.prob.setValue(eq["prob"])
        self.impact.setValue(eq["impact"])
        self.prob.blockSignals(False)
        self.impact.blockSignals(False)
        self._update_matrix()
        self._fill_matrix(build_matrix(proba))

    def run_analysis(self):
        """Кнопка «ЖИ талдауын іске қосу»: анализ + запись найденной аномалии в журнал."""
        eq = self._equipment()
        if eq is None:
            return
        if not self.db.can("diagnostics.run"):
            show_error(self, "Бұл әрекетке рұқсат жоқ.")
            return

        self._analyze()
        res = self.result
        if not res["ok"]:
            show_error(self, res["message"])
            return
        text = (f"{eq['code']} · {eq['name']}\n\nЖИ бағасы: {res['level']} "
                f"(ұсынылған P = {res['prob_score']})\n{res['recommendation']}")
        try:
            history_id = self.db.save_ai_analysis(eq["id"], res)
        except ValueError as error:
            show_error(self, str(error))
            return

        text += f"\n\nТалдау тарихқа сақталды. ID: {history_id}"

        last = res["last_out"]
        if last and self.db.can("diagnostics.run") and self.db.add_anomaly(eq["id"], last["sign"], last["change"],
                                        res["level"], last["ts"]):
            text += f"\n\nЖаңа ауытқу журналға жазылды: {last['sign']} ({last['change']})."
            self.changed.emit()
            self.refresh()
        show_info(self, text, "ЖИ талдауы")

    def show_ai_history(self):
        """Show saved AI analyses for selected equipment."""
        eq = self._equipment()

        if eq is None:
            show_error(self, "Алдымен жабдықты таңдаңыз.")
            return

        try:
            records = self.db.get_ai_history(eq["id"])
        except ValueError as error:
            show_error(self, str(error))
            return

        dialog = QDialog(self)
        dialog.setWindowTitle("ЖИ талдау тарихы")
        dialog.resize(1000, 700)

        layout = QVBoxLayout(dialog)

        layout.addWidget(label(
            f"{eq['code']} · {eq['name']}",
            "FieldLabel"
        ))

        layout.addWidget(label(
            f"Көрсетілген талдаулар саны: {len(records)}",
            "Muted"
        ))

        table = QTableWidget(len(records), 6)

        table.setHorizontalHeaderLabels([
            "ID", "Күні және уақыты",
            "Қауіп деңгейі", "P",
            "Өлшемдер", "Ауытқулар"
        ])

        table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )

        table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )

        for row, record in enumerate(records):
            values = [
                record["id"],
                record["created_at"].replace("T", " "),
                record["risk_level"],
                record["prob_score"],
                record["measurements"],
                record["out_count"]
            ]

            for column, value in enumerate(values):
                table.setItem(
                    row, column,
                    QTableWidgetItem(str(value))
                )

        layout.addWidget(table, 1)

        from PySide6.QtWidgets import QTextEdit

        details = QTextEdit()
        details.setReadOnly(True)

        def show_details():
            row = table.currentRow()

            if row < 0:
                return

            record = records[row]

            lines = [
                "ЖИ ТАЛДАУ НӘТИЖЕСІ",
                "",
                f"Қауіп деңгейі: {record['risk_level']}",
                f"Ұсынылған P: {record['prob_score']}",
                f"Өлшемдер саны: {record['measurements']}",
                f"Күмәнді нүктелер: {record['anomaly_count']}",
                "",
                "КҮЙ КЛАСЫНЫҢ ЫҚТИМАЛДЫҒЫ"
            ]

            for level, p in zip(
                LEVELS, record["probabilities"]
            ):
                lines.append(f"{level}: {p * 100:.1f}%")

            lines.extend([
                "",
                "БОЛЖАМ",
                *record["forecast"],
                "",
                "ҰСЫНЫС",
                record["recommendation"],
                "",
                "ТҮСІНДІРМЕ",
                *record["explanation"]
            ])

            details.setPlainText("\n".join(lines))

        table.itemSelectionChanged.connect(show_details)

        if records:
            table.selectRow(0)
            show_details()
        else:
            details.setPlainText(
                "Талдау тарихы әзірге бос. "
                "ЖИ талдауын іске қосыңыз."
            )

        layout.addWidget(details, 2)

        close_button = QPushButton("Жабу")
        close_button.clicked.connect(dialog.accept)
        layout.addWidget(close_button)

        dialog.exec()

    def apply_ai_score(self):
        """Инженер подтверждает оценку ИИ — она сохраняется как P в матрице рисков."""
        eq = self._equipment()
        if eq is None or not self.result or not self.result["ok"]:
            return
        prob = self.result["prob_score"]
        if not confirm(self, f"{eq['code']}: ықтималдық бағасын P = {eq['prob']} мәнінен "
                             f"P = {prob} мәніне өзгерту керек пе?\n"
                             f"Жаңа тәуекел: R = {prob} × {eq['impact']} = {prob * eq['impact']} "
                             f"({risk_level(prob * eq['impact'])})"):
            return
        try:
            self.db.set_risk(eq["id"], prob, eq["impact"], source="ЖИ ұсынысы")
        except ValueError as error:
            show_error(self, str(error))
            return
        self.changed.emit()
        self.refresh()

    def add_measurement(self):
        eq = self._equipment()
        if eq is None:
            return
        dialog = MeasurementDialog(self, eq)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                self.db.add_telemetry(eq["id"], dialog.pressure.value(),
                                      dialog.temperature.value())
            except ValueError as error:
                show_error(self, str(error))
                return
            self._analyze()

    def load_scenario(self):
        """Заменяет телеметрию тестовым сценарием — для проверки ИИ на разных данных."""
        eq = self._equipment()
        if eq is None:
            return
        title = self.scenario.currentText()
        if not confirm(self, f"{eq['code']} жабдығының телеметриясын «{title}» сынақ "
                             "сценарийімен алмастыру керек пе?\nАғымдағы өлшемдер жойылады."):
            return
        try:
            self.db.replace_telemetry(eq["id"], self.scenario.currentData())
        except ValueError as error:
            show_error(self, str(error))
            return
        self._analyze()

    # ------------------------------------------------------ матрица риска
    def _update_matrix(self):
        """Перерисовывает матрицу и пересчитывает R = P × I."""
        counts, codes = {}, {}
        for e in self.db.list_equipment():
            key = (e["prob"], e["impact"])
            counts[key] = counts.get(key, 0) + 1
            codes.setdefault(key, []).append(e["code"])
        selected = (self.prob.value(), self.impact.value())
        for (prob, impact), cell in self.cells.items():
            level = risk_level(prob * impact)
            bg, fg = RISK_STYLE[level]
            border = f"2px solid {PRIMARY}" if (prob, impact) == selected else "1px solid #ffffff"
            cell.setStyleSheet(
                f"QPushButton {{ background: {bg}; color: {fg}; border: {border}; "
                "border-radius: 6px; font-weight: 700; padding: 0; }")
            cell.setText(str(counts.get((prob, impact), "")))
            cell.setToolTip(f"P = {prob}, I = {impact}, R = {prob * impact} · {level}")
        score = risk_score(*selected)
        level = risk_level(score)
        self.risk_result.setText(f"R = {selected[0]} × {selected[1]} = {score} · {level}")
        self.risk_result.setStyleSheet(
            f"font-weight: 700; font-size: 14px; color: {RISK_STYLE[level][1]};")
        inside = codes.get(selected, [])
        self.cell_list.setText("Осы ұяшықтағы жабдық: " + (", ".join(inside) if inside else "жоқ"))

    def _cell_clicked(self, prob, impact):
        self.prob.setValue(prob)
        self.impact.setValue(impact)
        self._update_matrix()

    def save_risk(self):
        eq = self._equipment()
        if eq is None:
            return
        prob, impact = self.prob.value(), self.impact.value()
        if (prob, impact) == (eq["prob"], eq["impact"]):
            show_info(self, "Тәуекел бағасы өзгерген жоқ.")
            return
        try:
            self.db.set_risk(eq["id"], prob, impact)
        except ValueError as error:
            show_error(self, str(error))
            return
        self.changed.emit()
        self.refresh()
        show_info(self, f"{eq['code']}: R = {prob} × {impact} = {prob * impact} "
                        f"({risk_level(prob * impact)}) сақталды.")

    # ------------------------------------------------------------ TOPSIS
    def _fill_matrix(self, values):
        self.matrix.blockSignals(True)
        for r, row in enumerate(values):
            for c, value in enumerate(row):
                item = QTableWidgetItem(fmt(value, 1))
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.matrix.setItem(r, c, item)
        self.matrix.blockSignals(False)
        self.recalculate_topsis()

    def reset_topsis(self):
        for slider, weight in zip(self.sliders, DEFAULT_WEIGHTS):
            slider.blockSignals(True)
            slider.setValue(int(weight * 100))
            slider.blockSignals(False)
        proba = self.result["proba"] if self.result and self.result["ok"] else [1, 0, 0, 0]
        self._fill_matrix(build_matrix(proba))

    def _read_matrix(self):
        values = []
        for r in range(self.matrix.rowCount()):
            row = []
            for c in range(self.matrix.columnCount()):
                item = self.matrix.item(r, c)
                text = item.text().strip().replace(",", ".") if item else ""
                try:
                    number = float(text)
                except ValueError:
                    number = -1.0
                if number < 0:
                    raise ValueError(
                        f"«{ALTERNATIVES[r]}» / «{CRITERIA[c][0]}»: теріс емес сан енгізіңіз "
                        "(мысалы, 2,5).")
                row.append(number)
            values.append(row)
        return values

    def recalculate_topsis(self):
        raw = [slider.value() for slider in self.sliders]
        total = sum(raw)
        for value_label, weight in zip(self.weight_labels, raw):
            value_label.setText(fmt(weight / total, 2) if total else "0")
        self.topsis_result = None
        try:
            values = self._read_matrix()
            result = topsis(values, raw, [benefit for _, benefit in CRITERIA])
        except ValueError as error:
            self.topsis_error.setText(str(error))
            self.topsis_text.setText("")
            for bar in self.alt_bars:
                bar.set(0, 1, "—")
            return
        self.topsis_error.setText("")
        self.topsis_result = result
        for i, bar in enumerate(self.alt_bars):
            bar.set(float(result["closeness"][i]), 1.0, fmt(result["closeness"][i], 2))

        best = result["best"]
        order = " > ".join(
            f"{ALTERNATIVES[i]} ({fmt(result['closeness'][i], 2)})" for i in result["ranking"])
        top_criterion = CRITERIA[int(result["weights"].argmax())][0]
        self.topsis_text.setText(
            f"Ең жақсы балама — «{ALTERNATIVES[best]}»: C = {fmt(result['closeness'][best], 3)}. "
            f"Ол идеал шешімге ең жақын (D⁺ = {fmt(result['d_plus'][best], 3)}) және ең нашар "
            f"шешімнен алыс (D⁻ = {fmt(result['d_minus'][best], 3)}).\n"
            f"Рейтинг: {order}.\n"
            f"Салмағы ең үлкен өлшем: {top_criterion}. «Тәуекелді төмендету» бағаны ЖИ есептеген "
            "күй ықтималдықтарынан алынады.")

    def make_task(self):
        """Создаёт задачу ТО по лучшей альтернативе TOPSIS."""
        if not self.eid:
            return
        if self.topsis_result is None:
            show_error(self, "Алдымен TOPSIS кестесіндегі қателерді түзетіңіз.")
            return
        best = ALTERNATIVES[self.topsis_result["best"]]
        self.create_task.emit(self.eid, WORK_TYPES[best])
