"""Экран «Пайдаланушылар мен рөлдер»: учётные записи, роли и права, журнал действий."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QInputDialog,
    QLineEdit, QListWidget, QListWidgetItem, QSpinBox, QTabWidget, QVBoxLayout, QWidget,
)

import reports
from auth import (
    ADMIN, EQUIPMENT_SCOPE_ROLES, PERMISSION_LIST, ROLE_DESCRIPTIONS, ROLE_PERMISSIONS,
    ROLE_SCOPE_TEXT, ROLE_STYLE, ROLE_TITLES, ROLES, SUPERADMIN,
)
from database import DEFAULT_SETTINGS, SETTING_LABELS, to_display
from ui.login import TempPasswordDialog
from ui.widgets import (
    Card, PageBase, StatCard, badge_cell, confirm, fit_table_height, label, make_button,
    make_table, show_error, show_info, table_item,
)

USER_STATUS_STYLE = {
    "Белсенді": ("#e7f6ee", "#15803d"),
    "Бұғатталған": ("#fde4e6", "#c81e3a"),
    "Өшірілген": ("#eceff4", "#475569"),
    "Растауды күтуде": ("#fdf3cf", "#a16207"),
}


def _check_list(items, checked):
    """Список с флажками: items — [(текст, значение)]."""
    widget = QListWidget()
    widget.setMinimumHeight(140)
    for text, value in items:
        item = QListWidgetItem(text)
        item.setData(Qt.ItemDataRole.UserRole, value)
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(Qt.CheckState.Checked if value in checked else Qt.CheckState.Unchecked)
        widget.addItem(item)
    return widget


def _checked(widget):
    return [widget.item(i).data(Qt.ItemDataRole.UserRole) for i in range(widget.count())
            if widget.item(i).checkState() == Qt.CheckState.Checked]


class UserDialog(QDialog):
    """Создание и редактирование учётки: имя, роль, площадки и отдельное оборудование."""

    def __init__(self, parent, db, user=None):
        super().__init__(parent)
        self.db = db
        self.user = user
        self.setWindowTitle("Пайдаланушыны өңдеу" if user else "Пайдаланушы қосу")
        self.setMinimumWidth(520)
        form = QFormLayout(self)
        form.setSpacing(10)
        self.username = QLineEdit(user["username"] if user else "",
                                  placeholderText="латын әріптері, мысалы d.kasymov")
        self.username.setReadOnly(bool(user))
        self.full_name = QLineEdit(user["full_name"] if user else "")
        self.email = QLineEdit(user["email"] or "" if user else "", placeholderText="name@mail.kz")
        self.role = QComboBox()
        roles = db.session.assignable_roles()
        if user and user["role"] not in roles:          # текущая роль (Суперадмин) — только показ
            roles = [user["role"], *roles]
        for role in roles:
            self.role.addItem(ROLE_TITLES[role], role)
        if user:
            self.role.setCurrentIndex(self.role.findData(user["role"]))
        sites, eqs = db.user_scope(user["id"]) if user else (set(), set())
        self.sites = _check_list([(s, s) for s in db.all_sites()], sites)
        self.equipment = _check_list(
            [(f"{e['code']} · {e['name']} · {e['site']}", e["id"])
             for e in db.list_equipment(include_archived=True)], eqs)
        self.scope_hint = label("", "Muted", wrap=True)
        form.addRow("Логин *", self.username)
        form.addRow("Аты-жөні *", self.full_name)
        form.addRow("Электрондық пошта", self.email)
        form.addRow("Рөл *", self.role)
        form.addRow("Нысандар", self.sites)
        form.addRow("Жеке жабдық", self.equipment)
        form.addRow(self.scope_hint)
        self.error = label("", wrap=True)
        self.error.setStyleSheet("color: #c81e3a;")
        form.addRow(self.error)
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(make_button("Болдырмау", on_click=self.reject))
        buttons.addWidget(make_button("Сақтау", "primary", self.save))
        form.addRow(buttons)
        self.role.currentIndexChanged.connect(self._role_changed)
        self._role_changed()

    def _role_changed(self):
        role = self.role.currentData()
        self.sites.setEnabled(role != SUPERADMIN)
        self.equipment.setEnabled(role in EQUIPMENT_SCOPE_ROLES)
        self.scope_hint.setText(f"Қолжетімділік аймағы: {ROLE_SCOPE_TEXT[role]}.")

    def save(self):
        role = self.role.currentData()
        sites = _checked(self.sites)
        eqs = _checked(self.equipment) if role in EQUIPMENT_SCOPE_ROLES else []
        try:
            if self.user:
                self.db.update_user(self.user["id"], self.full_name.text(), role, sites, eqs,
                                    email=self.email.text())
            else:
                _, temp = self.db.create_user(self.username.text(), self.full_name.text(),
                                              role, sites, eqs, email=self.email.text())
                TempPasswordDialog(self, self.username.text().strip(), temp).exec()
        except ValueError as error:
            self.error.setText(str(error))
            return
        self.accept()


class SettingsDialog(QDialog):
    def __init__(self, parent, db):
        super().__init__(parent)
        self.db = db
        self.setWindowTitle("Жүйе баптаулары")
        form = QFormLayout(self)
        self.spins = {}
        form.addRow(label("Кіру қауіпсіздігі", "CardTitle"))
        for key in DEFAULT_SETTINGS:
            spin = QSpinBox(minimum=1, maximum=1440)
            spin.setValue(db.get_setting(key))
            form.addRow(SETTING_LABELS[key], spin)
            self.spins[key] = spin
        form.addRow(label("Электрондық пошта", "CardTitle"))
        form.addRow(label("Gmail — толық тегін. Google аккаунтында екі қадамды растауды "
                          "қосып, myaccount.google.com/apppasswords бетінде 16 әріпті "
                          "«қолданба құпиясөзін» жасаңыз да, төменге енгізіңіз.",
                          "Muted", wrap=True))
        smtp = db.mail_config()
        self.provider = QComboBox()
        import mailer
        for key, title in mailer.PROVIDERS.items():
            self.provider.addItem(title, key)
        self.provider.setCurrentIndex(max(0, self.provider.findData(smtp["mail_provider"])))
        form.addRow("Қызмет", self.provider)
        self.smtp = {}
        for key, title, hint in (("brevo_api_key", "Brevo API кілті", "xkeysib-..."),
                                 ("smtp_sender", "Жіберуші поштасы", "сіздің@gmail.com"),
                                 ("smtp_host", "SMTP сервері", "мысалы, smtp.gmail.com"),
                                 ("smtp_port", "Порт", "587 (TLS) немесе 465 (SSL)"),
                                 ("smtp_user", "Пайдаланушы", "логин / пошта"),
                                 ("smtp_password", "Құпиясөз", "Gmail: 16 әріпті қолданба құпиясөзі")):
            edit = QLineEdit(smtp[key], placeholderText=hint)
            if key in ("smtp_password", "brevo_api_key"):
                edit.setEchoMode(QLineEdit.EchoMode.Password)
            form.addRow(title, edit)
            self.smtp[key] = edit
        self.tls = QCheckBox("STARTTLS қолдану")
        self.tls.setChecked(smtp["smtp_tls"] != "0")
        form.addRow("", self.tls)
        self.twofa = QCheckBox("Кіру кезінде поштаға код сұрау (екі факторлы кіру)")
        self.twofa.setChecked(db.get_setting("login_2fa") == 1)
        form.addRow("", self.twofa)
        test = QHBoxLayout()
        self.test_to = QLineEdit(placeholderText="сынақ хат кімге")
        test.addWidget(self.test_to, 1)
        test.addWidget(make_button("Сынақ хат жіберу", on_click=self.send_test))
        form.addRow("Тексеру", test)
        self.provider.currentIndexChanged.connect(self._provider_changed)
        self._provider_changed()
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(make_button("Болдырмау", on_click=self.reject))
        buttons.addWidget(make_button("Сақтау", "primary", self.save))
        form.addRow(buttons)

    def save(self):
        try:
            self.db.set_settings({k: s.value() for k, s in self.spins.items()})
            self.db.set_mail_settings(self._mail_values())
        except ValueError as error:
            show_error(self, str(error))
            return
        self.accept()


def _mail_values(self):
    values = {k: e.text().strip() for k, e in self.smtp.items()}
    values["smtp_tls"] = "1" if self.tls.isChecked() else "0"
    values["mail_provider"] = self.provider.currentData()
    values["login_2fa"] = self.twofa.isChecked()
    return values


def _provider_changed(self):
    provider = self.provider.currentData()
    needed = {"gmail": {"smtp_sender", "smtp_password"},
              "brevo": {"brevo_api_key", "smtp_sender"},
              "smtp": set(self.smtp) - {"brevo_api_key"}}[provider]
    for key, edit in self.smtp.items():
        edit.setEnabled(key in needed)
    self.tls.setEnabled(provider == "smtp")


def _send_test(self):
    try:
        self.db.set_mail_settings(self._mail_values())
        self.db.send_test_email(self.test_to.text())
    except ValueError as error:
        show_error(self, str(error))
        return
    show_info(self, f"Сынақ хат жіберілді: {self.test_to.text().strip()}")


SettingsDialog._mail_values = _mail_values
SettingsDialog._provider_changed = _provider_changed
SettingsDialog.send_test = _send_test


class UsersPage(PageBase):
    def __init__(self, db):
        super().__init__("Пайдаланушылар мен рөлдер",
                         "Тіркелгілер, рөлдер және қолжетімділік аймағы")
        self.db = db
        s = db.session
        if db.can("settings.manage"):
            self.actions.addWidget(make_button("Баптаулар", on_click=self.open_settings))
            self.actions.addWidget(make_button("Резервтік көшірме", on_click=self.backup))
            self.actions.addWidget(make_button(
                "Көшірмені тексеру",
                on_click=self.check_backup
            ))
            self.actions.addWidget(make_button(
                "Қалпына келтіру",
                on_click=self.restore_database
            ))
        if db.can("users.read") and db.can("reports.export"):
            self.actions.addWidget(make_button("Экспорт", on_click=self.export_users))
        if db.can("users.manage"):
            self.actions.addWidget(make_button("+ Пайдаланушы қосу", "primary", self.add_user))

        # --- карточки статистики (считаются из базы)
        cards = QHBoxLayout()
        cards.setSpacing(16)
        self.card_active = StatCard("Белсенді пайдаланушылар")
        self.card_roles = StatCard("Рөлдер", "#7e22ce")
        self.card_locked = StatCard("Бұғатталған / өшірілген", "#d13447")
        self.card_sites = StatCard("Нысандарды қамту", "#15865c")
        for card in (self.card_active, self.card_roles, self.card_locked, self.card_sites):
            cards.addWidget(card)
        self.cards = QWidget()
        self.cards.setLayout(cards)
        cards.setContentsMargins(0, 0, 0, 0)
        self.body.addWidget(self.cards)
        self.cards.setVisible(db.can("users.read"))

        self.tabs = QTabWidget()
        if db.can("users.read"):
            self.tabs.addTab(self._build_users_tab(), "Пайдаланушылар")
            self.tabs.addTab(self._build_roles_tab(), "Рөлдер мен құқықтар")
        if db.can("audit.read"):
            self.tabs.addTab(self._build_audit_tab(), "Әрекеттер журналы")
        self.tabs.currentChanged.connect(self._fit_tabs)
        self._fit_tabs()
        self.body.addWidget(self.tabs)
        self.body.addStretch()
        self.subtitle_label.setText(
            f"Сіз: {s.full_name} · {s.role_title}" if s else "")

    def _fit_tabs(self):
        """Высота вкладок — по текущей странице, а не по самой высокой."""
        from PySide6.QtWidgets import QSizePolicy
        for i in range(self.tabs.count()):
            policy = (QSizePolicy.Policy.Preferred if i == self.tabs.currentIndex()
                      else QSizePolicy.Policy.Ignored)
            self.tabs.widget(i).setSizePolicy(QSizePolicy.Policy.Preferred, policy)
        self.tabs.adjustSize()

    # ----------------------------------------------------------- вкладки
    def _build_users_tab(self):
        card = Card()
        row = QHBoxLayout()
        self.search = QLineEdit(placeholderText="Аты немесе логин бойынша іздеу")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.refresh_users)
        row.addWidget(self.search, 2)
        self.role_filter = QComboBox()
        self.role_filter.addItem("Рөл: барлығы", "")
        for role in ROLES:
            self.role_filter.addItem(ROLE_TITLES[role], role)
        self.site_filter = QComboBox()
        self.status_filter = QComboBox()
        self.status_filter.addItem("Күйі: барлығы", "")
        for status in USER_STATUS_STYLE:
            self.status_filter.addItem(status, status)
        for combo in (self.role_filter, self.site_filter, self.status_filter):
            combo.currentIndexChanged.connect(self.refresh_users)
            row.addWidget(combo, 1)
        card.box.addLayout(row)
        head = QHBoxLayout()
        head.addWidget(label("Тіркелгілер", "CardTitle"), 1)
        self.counter = label("", "Muted")
        head.addWidget(self.counter)
        card.box.addLayout(head)
        self.table = make_table(
            ["ПАЙДАЛАНУШЫ", "ЛОГИН", "РӨЛ", "ҚОЛЖЕТІМДІЛІК АЙМАҒЫ", "КҮЙІ", "СОҢҒЫ КІРУ", "ӘРЕКЕТ"],
            stretch_column=3, fixed={2: 140, 4: 175, 6: 370})
        card.box.addWidget(self.table)
        self.empty = label("Сүзгіге сәйкес пайдаланушы жоқ", "Muted")
        card.box.addWidget(self.empty)
        card.box.addStretch()
        return card

    def _build_roles_tab(self):
        holder = QWidget()
        box = QVBoxLayout(holder)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(16)
        card = Card("Жүйелік рөлдер",
                    "Алты кіріктірілген рөл. Құқықтар матрицасы бекітілген және бұл жерден "
                    "өңделмейді — пайдаланушыға тек рөл мен аймақ тағайындалады.")
        self.roles_table = make_table(
            ["РӨЛ", "СИПАТТАМА", "ПАЙДАЛАНУШЫЛАР", "ҚОЛЖЕТІМДІЛІК АЙМАҒЫ", "ҚҰҚЫҚТАР"],
            fixed={0: 150})
        card.box.addWidget(self.roles_table)
        box.addWidget(card)

        matrix = Card("Құқықтар матрицасы", "✓ — рұқсат етілген, — — рұқсат жоқ")
        self.matrix = make_table(["ҚҰҚЫҚ", "КОД"] + [ROLE_TITLES[r].upper() for r in ROLES],
                                 stretch_column=0)
        self.matrix.setRowCount(len(PERMISSION_LIST))
        for i, (code, title, group) in enumerate(PERMISSION_LIST):
            self.matrix.setItem(i, 0, table_item(f"{group} · {title}"))
            self.matrix.setItem(i, 1, table_item(code, color="#64748b"))
            for j, role in enumerate(ROLES):
                ok = code in ROLE_PERMISSIONS[role]
                item = table_item("✓" if ok else "—", bold=ok,
                                  color="#15803d" if ok else "#9aa5b5")
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.matrix.setItem(i, j + 2, item)
        fit_table_height(self.matrix)
        matrix.box.addWidget(self.matrix)
        box.addWidget(matrix)
        return holder

    def _build_audit_tab(self):
        card = Card()
        row = QHBoxLayout()
        self.audit_search = QLineEdit(placeholderText="Пайдаланушы, нысан немесе әрекет")
        self.audit_search.setClearButtonEnabled(True)
        self.audit_search.textChanged.connect(self.refresh_audit)
        row.addWidget(self.audit_search, 2)
        self.audit_action = QComboBox()
        self.audit_action.currentIndexChanged.connect(self.refresh_audit)
        row.addWidget(self.audit_action, 1)
        if self.db.can("audit.export"):
            row.addWidget(make_button("Журналды экспорттау", on_click=self.export_audit))
        card.box.addLayout(row)
        self.audit = make_table(["УАҚЫТЫ", "ПАЙДАЛАНУШЫ", "ӘРЕКЕТ", "НЫСАН", "МӘЛІМЕТ"],
                                stretch_column=4)
        card.box.addWidget(self.audit)
        self.audit_note = label("Соңғы 300 жазба көрсетіледі. Ескі жазбаларда тіркелгі "
                                "байланысы болмауы мүмкін.", "Muted")
        card.box.addWidget(self.audit_note)
        card.box.addStretch()
        return card

    # -------------------------------------------------------- обновление
    def refresh(self):
        if self.db.can("users.read"):
            stats = self.db.user_stats()
            self.card_active.set(stats["active"], f"барлығы {stats['total']} тіркелгі · "
                                                  f"растауды күтуде: {stats['pending']}")
            self.card_roles.set(len(ROLES), "кіріктірілген, бекітілген құқықтар")
            self.card_locked.set(f"{stats['locked']} / {stats['inactive']}",
                                 "бұғатталған / өшірілген")
            self.card_sites.set(f"{stats['sites_covered']} / {stats['sites_total']}",
                                "нысанға пайдаланушы тағайындалған")
            current = self.site_filter.currentData()
            self.site_filter.blockSignals(True)
            self.site_filter.clear()
            self.site_filter.addItem("Нысан: барлығы", "")
            for site in self.db.all_sites():
                self.site_filter.addItem(site, site)
            self.site_filter.setCurrentIndex(max(0, self.site_filter.findData(current)))
            self.site_filter.blockSignals(False)
            self.refresh_users()
            self.refresh_roles(stats)
        if self.db.can("audit.read"):
            current = self.audit_action.currentData()
            self.audit_action.blockSignals(True)
            self.audit_action.clear()
            self.audit_action.addItem("Әрекет: барлығы", "")
            for action in sorted({r["action"] for r in self.db.list_audit(limit=2000)}):
                self.audit_action.addItem(action, action)
            self.audit_action.setCurrentIndex(max(0, self.audit_action.findData(current)))
            self.audit_action.blockSignals(False)
            self.refresh_audit()

    def _scope_text(self, u):
        if u["role"] == SUPERADMIN:
            return "Барлық нысандар"
        sites, eqs = self.db.user_scope(u["id"])
        return self.db._scope_text(sites, eqs)

    def refresh_users(self):
        users = self.db.list_users(self.search.text(), self.role_filter.currentData() or "",
                                   self.site_filter.currentData() or "",
                                   self.status_filter.currentData() or "")
        self.counter.setText(f"{len(users)} пайдаланушы")
        self.table.setRowCount(len(users))
        for i, u in enumerate(users):
            name = u["full_name"] + ("  (сіз)" if u["id"] == self.db.session.user_id else "")
            self.table.setItem(i, 0, table_item(name, bold=True))
            self.table.setItem(i, 1, table_item(u["username"], color="#64748b"))
            self.table.setCellWidget(i, 2, badge_cell(ROLE_TITLES[u["role"]], ROLE_STYLE))
            scope = table_item(self._scope_text(u))
            scope.setToolTip(scope.text())
            self.table.setItem(i, 3, scope)
            status = self.db.user_status(u)
            self.table.setCellWidget(i, 4, badge_cell(status, USER_STATUS_STYLE))
            last = u["last_login"]
            self.table.setItem(i, 5, table_item(
                (to_display(last) + " " + last[11:16]) if last else "—", color="#64748b"))
            self.table.setCellWidget(i, 6, self._actions(u, status))
        fit_table_height(self.table)
        self.table.setVisible(bool(users))
        self.empty.setVisible(not users)

    def _actions(self, u, status):
        holder = QWidget()
        box = QHBoxLayout(holder)
        box.setContentsMargins(4, 0, 4, 0)
        box.setSpacing(2)
        if self.db.can_manage_user(u) and u["id"] != self.db.session.user_id:
            uid = u["id"]
            box.addWidget(make_button("Өңдеу", "link", lambda: self.edit_user(uid)))
            box.addWidget(make_button("Құпиясөз", "link", lambda: self.reset_password(uid)))
            if status == "Бұғатталған":
                box.addWidget(make_button("Бұғатты алу", "link", lambda: self.unlock(uid)))
            if u["pending"]:
                box.addWidget(make_button("Растау", "link", lambda: self.approve(uid)))
            else:
                box.addWidget(make_button("Өшіру" if u["is_active"] else "Қосу", "link",
                                          lambda: self.toggle_active(uid)))
            if self.db.can("users.grant_superadmin") and u["role"] != SUPERADMIN \
                    and status == "Белсенді":
                box.addWidget(make_button("Суперадмин", "link", lambda: self.grant(uid)))
        box.addStretch()
        return holder

    def refresh_roles(self, stats):
        self.roles_table.setRowCount(len(ROLES))
        for i, role in enumerate(ROLES):
            self.roles_table.setCellWidget(i, 0, badge_cell(ROLE_TITLES[role], ROLE_STYLE))
            desc = table_item(ROLE_DESCRIPTIONS[role])
            desc.setToolTip(ROLE_DESCRIPTIONS[role])
            self.roles_table.setItem(i, 1, desc)
            self.roles_table.setItem(i, 2, table_item(stats["by_role"][role], bold=True))
            self.roles_table.setItem(i, 3, table_item(ROLE_SCOPE_TEXT[role], color="#64748b"))
            self.roles_table.setItem(i, 4, table_item(
                f"{len(ROLE_PERMISSIONS[role])} / {len(PERMISSION_LIST)}"))
        fit_table_height(self.roles_table)

    def refresh_audit(self):
        rows = self.db.list_audit(self.audit_search.text(),
                                  self.audit_action.currentData() or "", limit=300)
        self.audit.setRowCount(len(rows))
        for i, r in enumerate(rows):
            self.audit.setItem(i, 0, table_item(to_display(r["ts"]) + " " + r["ts"][11:16],
                                                color="#64748b"))
            user = r["user"] + ("" if r["user_id"] or r["user"] == "Жүйе" else "  (тіркелгісіз)")
            self.audit.setItem(i, 1, table_item(user))
            self.audit.setItem(i, 2, table_item(r["action"], bold=True))
            self.audit.setItem(i, 3, table_item(r["code"]))
            details = r["details"] or ""
            if r["before_value"] or r["after_value"]:
                details += f"\nДейін: {r['before_value']}\nКейін: {r['after_value']}"
            item = table_item((r["details"] or "").replace("\n", " "))
            item.setToolTip(details)
            self.audit.setItem(i, 4, item)
        fit_table_height(self.audit)

    # ----------------------------------------------------------- действия
    def _run(self, func, *args):
        try:
            result = func(*args)
        except ValueError as error:
            show_error(self, str(error))
            return None
        self.refresh()
        return result if result is not None else True

    def add_user(self):
        if UserDialog(self, self.db).exec() == QDialog.DialogCode.Accepted:
            self.refresh()

    def edit_user(self, uid):
        user = self.db._user_row(uid)
        if UserDialog(self, self.db, user).exec() == QDialog.DialogCode.Accepted:
            self.refresh()

    def reset_password(self, uid):
        user = self.db._user_row(uid)
        if not confirm(self, f"«{user['username']}» құпиясөзін қалпына келтіру керек пе?\n"
                             "Жаңа уақытша құпиясөз беріледі."):
            return
        temp = self._run(self.db.reset_password, uid)
        if temp:
            TempPasswordDialog(self, user["username"], temp).exec()

    def unlock(self, uid):
        self._run(self.db.unlock_user, uid)

    def approve(self, uid):
        """Одобрение регистрации: назначить область (и при желании роль), затем включить."""
        user = self.db._user_row(uid)
        show_info(self, f"«{user['username']}» тіркелуін растау үшін рөл мен нысандарды "
                        "тағайындаңыз.")
        if UserDialog(self, self.db, user).exec() == QDialog.DialogCode.Accepted:
            self._run(self.db.set_user_active, uid, True)

    def toggle_active(self, uid):
        user = self.db._user_row(uid)
        if user["is_active"] and not confirm(
                self, f"«{user['username']}» тіркелгісін өшіру керек пе?\n"
                      "Пайдаланушы жүйеге кіре алмайды, тарихы сақталады."):
            return
        self._run(self.db.set_user_active, uid, not user["is_active"])

    def grant(self, uid):
        user = self.db._user_row(uid)
        if not confirm(self, f"«{user['full_name']}» ({user['username']}) пайдаланушысына "
                             "Суперадмин рөлін беру керек пе?\nОл бүкіл жүйеге толық "
                             "қолжетімділік алады. Әрекет журналға жазылады.", "Қорғалған әрекет"):
            return
        password, ok = QInputDialog.getText(self, "Растау", "Өз құпиясөзіңізді енгізіңіз:",
                                            QLineEdit.EchoMode.Password)
        if ok and self._run(self.db.grant_superadmin, uid, password):
            show_info(self, f"«{user['username']}» енді Суперадмин.")

    def open_settings(self):
        if SettingsDialog(self, self.db).exec() == QDialog.DialogCode.Accepted:
            self.refresh()

    def backup(self):
        path, _ = QFileDialog.getSaveFileName(self, "Резервтік көшірме",
                                              "infrawatch_backup.db", "SQLite (*.db)")
        if path and self._run(self.db.backup, path):
            show_info(self, f"Резервтік көшірме сақталды:\n{path}")

    def check_backup(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Резервтік көшірмені тексеру",
            "",
            "SQLite (*.db *.sqlite *.sqlite3)"
        )

        if not path:
            return

        try:
            info = self.db.validate_backup(path)
        except (ValueError, OSError) as error:
            show_error(self, str(error))
            return

        records = info["records"]

        text = (
            "Резервтік көшірме жарамды.\\n\\n"
            f"Файл: {info['path']}\n"
            f"Көлемі: {info['size_bytes'] / 1024:.1f} KB\n"
            f"Күні: {info['modified_at']}\n"
            f"Кестелер: {info['tables']}\n\n"
            f"Жабдықтар: {records['equipment']}\n"
            f"Пайдаланушылар: {records['users']}\n"
            f"Телеметрия: {records['telemetry']}\n"
            f"Тапсырмалар: {records['tasks']}\n"
            f"ЖИ талдаулары: {records['ai_analysis_history']}"
        )

        show_info(self, text, "Көшірмені тексеру")

    def restore_database(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Деректер қорын қалпына келтіру",
            "",
            "SQLite (*.db *.sqlite *.sqlite3)"
        )

        if not path:
            return

        try:
            info = self.db.validate_backup(path)
        except (ValueError, OSError) as error:
            show_error(self, str(error))
            return

        if not confirm(
            self,
            "Ағымдағы деректер таңдалған көшірмемен "
            "алмастырылады.\\n"
            "Алдымен қауіпсіздік көшірмесі жасалады.\\n"
            "Қалпына келтіруден кейін қайта кіру қажет.\\n\\n"
            f"Файл: {info['path']}\\n\\n"
            "Жалғастыру керек пе?",
            "Деректер қорын қалпына келтіру"
        ):
            return

        window = self.window()

        if not callable(getattr(window, "logout", None)):
            show_error(
                self,
                "Қауіпсіз қайта кіру механизмі қолжетімсіз."
            )
            return

        try:
            result = self.db.restore_backup(path)
        except (ValueError, OSError) as error:
            show_error(self, str(error))
            return

        # Close the previous window and require a new login.
        window.logout()

    def _export(self, permission, title, headers, rows, filename):
        try:
            self.db.require(permission, title)
        except ValueError as error:
            show_error(self, str(error))
            return
        path, _ = QFileDialog.getSaveFileName(self, "Экспорт", filename, "Excel (*.xlsx)")
        if not path:
            return
        try:
            reports.export_table_xlsx(path, title, "InfraWatch AI 360", headers, rows)
        except OSError as error:
            show_error(self, f"Файлды сақтау мүмкін болмады:\n{error}")
            return
        self.db.log_export(title, len(rows))
        show_info(self, f"{len(rows)} жол сақталды:\n{path}")

    def export_users(self):
        users = self.db.list_users(self.search.text(), self.role_filter.currentData() or "",
                                   self.site_filter.currentData() or "",
                                   self.status_filter.currentData() or "")
        rows = [[u["full_name"], u["username"], ROLE_TITLES[u["role"]], self._scope_text(u),
                 self.db.user_status(u), u["last_login"] or ""] for u in users]
        self._export("reports.export", "Пайдаланушылар",
                     ["Аты-жөні", "Логин", "Рөл", "Аймақ", "Күйі", "Соңғы кіру"], rows,
                     "paidalanushylar.xlsx")

    def export_audit(self):
        rows = [[r["ts"], r["user"], r["action"], r["code"], r["details"],
                 r["before_value"] or "", r["after_value"] or ""]
                for r in self.db.list_audit(self.audit_search.text(),
                                            self.audit_action.currentData() or "", limit=5000)]
        self._export("audit.export", "Әрекеттер журналы",
                     ["Уақыты", "Пайдаланушы", "Әрекет", "Нысан", "Мәлімет", "Дейін", "Кейін"],
                     rows, "areketter_jurnaly.xlsx")
