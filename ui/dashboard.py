"""Экран «Бақылау тақтасы»: сводка, распределение рисков, предупреждения."""
from datetime import date, timedelta

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget

from database import to_display
from decision import LEVELS
from ui.styles import RISK_COLOR, RISK_STYLE
from ui.widgets import (
    BarRow, Card, PageBase, StatCard, badge, badge_cell, clear_layout, fit_table_height,
    fmt, label, make_button, make_table, show_error, table_item,
)

SERVICE_SOON_DAYS = 7


class DashboardPage(PageBase):
    open_equipment = Signal(int)     # открыть паспорт оборудования
    plan_task = Signal(int)          # создать задачу ТО для оборудования

    def __init__(self, db):
        super().__init__("Инфрақұрылым жағдайы", "Нысандардағы жабдықтың қысқаша көрінісі")
        self.db = db

        # --- четыре карточки статистики
        cards = QHBoxLayout()
        cards.setSpacing(16)
        self.card_total = StatCard("Жалпы жабдық")
        self.card_online = StatCard("Желіде", "#15865c")
        self.card_risk = StatCard("Қауіп деңгейі жоғары", "#d13447")
        self.card_service = StatCard("Қызмет мерзімі жақын", "#d9730d")
        for card in (self.card_total, self.card_online, self.card_risk, self.card_service):
            cards.addWidget(card)
        self.body.addLayout(cards)

        # --- распределение по уровням риска и список «Назар аудару қажет»
        middle = QHBoxLayout()
        middle.setSpacing(16)
        risk_card = Card("Қауіп деңгейі бойынша", "Жабдық саны")
        self.bars = {}
        for level in LEVELS:
            self.bars[level] = BarRow(level, RISK_COLOR[level])
            risk_card.box.addWidget(self.bars[level])
        risk_card.box.addStretch()
        middle.addWidget(risk_card, 1)

        attention_card = Card("Назар аудару қажет")
        self.attention = QVBoxLayout()
        self.attention.setSpacing(8)
        attention_card.box.addLayout(self.attention)
        attention_card.box.addStretch()
        middle.addWidget(attention_card, 1)
        self.body.addLayout(middle)

        # --- последние аномалии
        alerts_card = Card("Соңғы ескертулер")
        self.table = make_table(["УАҚЫТ", "ЖАБДЫҚ", "БЕЛГІ", "НЫСАН", "ҚАУІП", "РАСТАУ", "ӘРЕКЕТ"],
                                fixed={4: 120, 5: 170, 6: 170})
        alerts_card.box.addWidget(self.table)
        self.empty = label("Ескертулер жоқ", "Muted")
        alerts_card.box.addWidget(self.empty)
        self.body.addWidget(alerts_card)
        self.body.addStretch()

    # --------------------------------------------------------------
    def refresh(self):
        equipment = self.db.list_equipment()
        today = date.today().isoformat()
        soon = (date.today() + timedelta(days=SERVICE_SOON_DAYS)).isoformat()

        total = len(equipment)
        online = sum(1 for e in equipment if e["status"] == "Желіде")
        high = [e for e in equipment if e["risk_level"] in ("Жоғары", "Сыни")]
        due = [e for e in equipment if e["next_service"] and e["next_service"] <= soon]
        share = fmt(online / total * 100) if total else "0"
        self.card_total.set(total, "тізілімде")
        self.card_online.set(online, f"{share} % қолжетімді")
        self.card_risk.set(len(high), "жедел қарау қажет")
        self.card_service.set(len(due), f"алдағы {SERVICE_SOON_DAYS} күнде немесе мерзімі өткен")

        for level in LEVELS:
            count = sum(1 for e in equipment if e["risk_level"] == level)
            self.bars[level].set(count, total)

        # «Назар аудару қажет»: самые рискованные и те, у кого подходит срок ТО
        clear_layout(self.attention)
        latest_sign = {}
        for a in self.db.list_anomalies(limit=50):
            latest_sign.setdefault(a["equipment_id"], a["sign"])
        candidates = sorted(equipment, key=lambda e: -e["prob"] * e["impact"])
        shown = 0
        for e in candidates:
            service_due = bool(e["next_service"]) and e["next_service"] <= soon
            if e["risk_level"] == "Төмен" and not service_due:
                continue
            if service_due:
                state = "мерзімі өтті" if e["next_service"] < today else "мерзімі жақын"
                reason = f"Қызмет көрсету {state}: {to_display(e['next_service'])}"
            else:
                reason = latest_sign.get(e["id"], f"Тәуекел R = {e['prob'] * e['impact']}")
            self.attention.addWidget(self._attention_row(e, reason, service_due))
            shown += 1
            if shown == 4:
                break
        if not shown:
            self.attention.addWidget(label("Барлық жабдық қалыпты күйде", "Muted"))

        # Таблица последних предупреждений
        anomalies = self.db.list_anomalies(limit=6)
        self.table.setRowCount(len(anomalies))
        for row, a in enumerate(anomalies):
            self.table.setItem(row, 0, table_item(a["ts"][11:16] + "  " + to_display(a["ts"]),
                                                  color="#64748b"))
            self.table.setItem(row, 1, table_item(f"{a['code']} · {a['name']}", bold=True))
            self.table.setItem(row, 2, table_item(a["sign"]))
            self.table.setItem(row, 3, table_item(a["site"], color="#64748b"))
            self.table.setCellWidget(row, 4, badge_cell(a["level"], RISK_STYLE))
            self.table.setCellWidget(row, 5, self._ack_cell(a))
            actions = QWidget()
            box = QHBoxLayout(actions)
            box.setContentsMargins(0, 0, 0, 0)
            button = make_button("Ашу →", "link")
            button.clicked.connect(lambda _=False, eid=a["equipment_id"]: self.open_equipment.emit(eid))
            box.addWidget(button)
            if self.db.can("tasks.request") and not self.db.can("tasks.create"):
                esc = make_button("Өтінім", "link")
                esc.setToolTip("Инженерге өтінім / эскалация жіберу")
                esc.clicked.connect(lambda _=False, eid=a["equipment_id"]: self.plan_task.emit(eid))
                box.addWidget(esc)
            box.addStretch()
            self.table.setCellWidget(row, 6, actions)
        fit_table_height(self.table)
        self.table.setVisible(bool(anomalies))
        self.empty.setVisible(not anomalies)

    def _ack_cell(self, a):
        """Подтверждение получения предупреждения (Оператор, Инженер)."""
        if a["ack_at"]:
            text = label(f"✓ {a['ack_by'].split(' (')[0]}", "Muted")
            text.setToolTip(f"{a['ack_by']} · {to_display(a['ack_at'])} {a['ack_at'][11:16]}")
            return text
        if not self.db.can("alerts.ack"):
            return label("Расталмаған", "Muted")
        button = make_button("Алдым, растау", "small")
        button.clicked.connect(lambda _=False, aid=a["id"]: self._acknowledge(aid))
        return button

    def _acknowledge(self, aid):
        try:
            self.db.acknowledge_anomaly(aid)
        except ValueError as error:
            show_error(self, str(error))
        self.refresh()

    def _attention_row(self, e, reason, service_due):
        row = QFrame()
        row.setObjectName("Row")
        box = QHBoxLayout(row)
        box.setContentsMargins(12, 8, 12, 8)
        box.addWidget(badge(e["risk_level"], RISK_STYLE), 0, Qt.AlignmentFlag.AlignVCenter)
        texts = QVBoxLayout()
        texts.setSpacing(0)
        title = label(f"{e['code']} · {e['name']}")
        title.setStyleSheet("font-weight: 700;")
        texts.addWidget(title)
        texts.addWidget(label(reason, "Muted"))
        box.addLayout(texts, 1)
        if service_due and (self.db.can("tasks.create") or self.db.can("tasks.request")):
            plan = make_button("Жоспарлау", "link")
            plan.clicked.connect(lambda _=False, eid=e["id"]: self.plan_task.emit(eid))
            box.addWidget(plan)
        open_button = make_button("Ашу", "small")
        open_button.clicked.connect(lambda _=False, eid=e["id"]: self.open_equipment.emit(eid))
        box.addWidget(open_button)
        return row
