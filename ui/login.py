"""Окна входа: вход, мастер первого Суперадмина, смена пароля, показ временного пароля."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QVBoxLayout,
)

from auth import MIN_PASSWORD_LENGTH, AuthError, password_problem
from ui.widgets import label, make_button


def _password_edit(placeholder=""):
    edit = QLineEdit(placeholderText=placeholder)
    edit.setEchoMode(QLineEdit.EchoMode.Password)
    return edit


def _header(box, title, subtitle):
    brand = QHBoxLayout()
    logo = QLabel("I")
    logo.setObjectName("Logo")
    logo.setFixedSize(34, 34)
    logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
    brand.addWidget(logo)
    brand.addWidget(label("InfraWatch AI 360", "Brand"), 1)
    box.addLayout(brand)
    box.addSpacing(8)
    box.addWidget(label(title, "H1"))
    box.addWidget(label(subtitle, "Sub", wrap=True))


def _error_label():
    error = label("", wrap=True)
    error.setStyleSheet("color: #c81e3a;")
    return error


class LoginDialog(QDialog):
    """Вход в систему. После успеха self.session и self.must_change заполнены."""

    def __init__(self, db, username=""):
        super().__init__()
        self.db = db
        self.session = None
        self.must_change = False
        self.setWindowTitle("InfraWatch AI 360 · Кіру")
        self.setMinimumWidth(400)
        box = QVBoxLayout(self)
        box.setContentsMargins(28, 24, 28, 24)
        box.setSpacing(10)
        _header(box, "Жүйеге кіру", "Логин мен құпиясөзді енгізіңіз")
        form = QFormLayout()
        self.username = QLineEdit(username, placeholderText="Логин")
        self.password = _password_edit("Құпиясөз")
        form.addRow("Логин", self.username)
        form.addRow("Құпиясөз", self.password)
        box.addLayout(form)
        self.error = _error_label()
        box.addWidget(self.error)
        box.addWidget(make_button("Құпиясөзді ұмыттыңыз ба?", "link", self.forgot), 0,
                      Qt.AlignmentFlag.AlignLeft)
        buttons = QHBoxLayout()
        buttons.addWidget(make_button("Тіркелу", "link", self.register))
        buttons.addStretch()
        buttons.addWidget(make_button("Шығу", on_click=self.reject))
        self.ok = make_button("Кіру", "primary", self.try_login)
        self.ok.setDefault(True)
        buttons.addWidget(self.ok)
        box.addLayout(buttons)
        (self.password if username else self.username).setFocus()

    def forgot(self):
        dialog = ForgotPasswordDialog(self, self.db, self.username.text())
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.username.setText(dialog.username_value)
            self.error.setStyleSheet("color: #15803d;")
            self.error.setText("Құпиясөз өзгертілді. Жаңа құпиясөзбен кіріңіз.")
            self.password.setFocus()

    def register(self):
        dialog = RegisterDialog(self, self.db)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.username.setText(dialog.username_value)
            self.error.setStyleSheet("color: #15803d;")
            self.error.setText("Өтінім жіберілді. Әкімші растағаннан кейін кіре аласыз.")

    def try_login(self):
        self.error.setStyleSheet("color: #c81e3a;")
        try:
            self.session, self.must_change = self.db.authenticate(
                self.username.text(), self.password.text())
        except AuthError as error:
            self.password.clear()
            self.error.setText(str(error))
            return
        finally:
            self.password.clear()
        if self.session is None:                    # нужен код из письма (второй шаг)
            step = LoginCodeDialog(self, self.db)
            if step.exec() != QDialog.DialogCode.Accepted:
                self.db.pending_login = None
                self.error.setText("Кіру тоқтатылды: код енгізілмеді.")
                return
            self.session, self.must_change = step.session, step.must_change
        self.accept()


class LoginCodeDialog(QDialog):
    """Второй шаг входа: 6-значный код, отправленный на почту пользователя."""

    def __init__(self, parent, db):
        super().__init__(parent)
        from database import mask_email
        self.db = db
        self.session = None
        self.must_change = False
        self.setWindowTitle("Кіруді растау")
        self.setMinimumWidth(420)
        email = db._user_row(db.pending_login)["email"]
        box = QVBoxLayout(self)
        box.setContentsMargins(24, 20, 24, 20)
        box.addWidget(label("Поштаға код жіберілді", "H1"))
        box.addWidget(label(f"{mask_email(email)} поштасына 6 таңбалы код жіберілді. "
                            f"Код {db.CODE_MINUTES} минут жарамды.", "Sub", wrap=True))
        self.code = QLineEdit(placeholderText="______")
        self.code.setMaxLength(6)
        self.code.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.code.setStyleSheet("font-size: 22px; letter-spacing: 6px; font-weight: 700;")
        box.addWidget(self.code)
        self.info = _error_label()
        box.addWidget(self.info)
        buttons = QHBoxLayout()
        buttons.addWidget(make_button("Кодты қайта жіберу", "link", self.resend))
        buttons.addStretch()
        buttons.addWidget(make_button("Болдырмау", on_click=self.reject))
        ok = make_button("Растау", "primary", self.confirm)
        ok.setDefault(True)
        buttons.addWidget(ok)
        box.addLayout(buttons)
        self.code.setFocus()

    def resend(self):
        try:
            self.db.resend_login_code()
        except ValueError as error:
            self.info.setStyleSheet("color: #c81e3a;")
            self.info.setText(str(error))
            return
        self.info.setStyleSheet("color: #15803d;")
        self.info.setText("Жаңа код жіберілді.")

    def confirm(self):
        try:
            self.session, self.must_change = self.db.complete_login(self.code.text())
        except ValueError as error:
            self.info.setStyleSheet("color: #c81e3a;")
            self.info.setText(str(error))
            self.code.clear()
            return
        self.accept()


class FirstRunDialog(QDialog):
    """Мастер первого запуска: создание первой учётной записи Суперадмина."""

    def __init__(self, db):
        super().__init__()
        self.db = db
        self.username_value = ""
        self.setWindowTitle("InfraWatch AI 360 · Бірінші іске қосу")
        self.setMinimumWidth(460)
        box = QVBoxLayout(self)
        box.setContentsMargins(28, 24, 28, 24)
        box.setSpacing(10)
        _header(box, "Суперадмин тіркелгісін құру",
                "Дерекқорда белсенді пайдаланушы жоқ. Жүйені басқаратын бірінші "
                "Суперадмин тіркелгісін құрыңыз. Әдепкі логин мен құпиясөз жоқ.")
        form = QFormLayout()
        self.full_name = QLineEdit(placeholderText="Мысалы, Айдана Сәрсенова")
        self.username = QLineEdit(placeholderText="латын әріптері, мысалы a.sarsenova")
        self.email = QLineEdit(placeholderText="құпиясөзді қалпына келтіру үшін")
        self.password = _password_edit(f"кемінде {MIN_PASSWORD_LENGTH} таңба, әріп пен сан")
        self.password2 = _password_edit("қайталаңыз")
        form.addRow("Аты-жөні *", self.full_name)
        form.addRow("Логин *", self.username)
        form.addRow("Электрондық пошта", self.email)
        form.addRow("Құпиясөз *", self.password)
        form.addRow("Құпиясөзді растау *", self.password2)
        box.addLayout(form)
        self.error = _error_label()
        box.addWidget(self.error)
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(make_button("Болдырмау", on_click=self.reject))
        buttons.addWidget(make_button("Құру", "primary", self.create))
        box.addLayout(buttons)

    def create(self):
        if self.password.text() != self.password2.text():
            self.error.setText("Құпиясөздер сәйкес келмейді.")
            return
        try:
            self.db.create_first_superadmin(
                self.username.text(), self.full_name.text(), self.password.text(),
                self.email.text())
        except ValueError as error:
            self.error.setText(str(error))
            return
        self.username_value = self.username.text().strip()
        self.password.clear()
        self.password2.clear()
        self.accept()


class RegisterDialog(QDialog):
    """Самостоятельная регистрация: роль «Пайдаланушы», вход после одобрения админа."""

    def __init__(self, parent, db):
        super().__init__(parent)
        self.db = db
        self.username_value = ""
        self.setWindowTitle("Тіркелу")
        self.setMinimumWidth(440)
        box = QVBoxLayout(self)
        box.setContentsMargins(24, 20, 24, 20)
        box.addWidget(label("Жаңа тіркелгі", "H1"))
        box.addWidget(label("Тіркелгенде «Пайдаланушы» рөлі беріледі (тек қарау). "
                            "Әкімші өтінімді растап, нысандарды тағайындағаннан кейін кіре "
                            "аласыз.", "Sub", wrap=True))
        form = QFormLayout()
        self.full_name = QLineEdit()
        self.username = QLineEdit(placeholderText="латын әріптері, мысалы a.nurlan")
        self.email = QLineEdit(placeholderText="name@mail.kz")
        self.password = _password_edit(f"кемінде {MIN_PASSWORD_LENGTH} таңба, әріп пен сан")
        self.password2 = _password_edit("қайталаңыз")
        form.addRow("Аты-жөні *", self.full_name)
        form.addRow("Логин *", self.username)
        email_row = QHBoxLayout()
        email_row.addWidget(self.email, 1)
        self.verify = db.mail_ready()               # почта подтверждается кодом из письма
        self.code = QLineEdit(placeholderText="поштаға келген 6 сан")
        self.code.setMaxLength(6)
        if self.verify:
            email_row.addWidget(make_button("Код жіберу", on_click=self.send_code))
        form.addRow("Электрондық пошта *", email_row)
        if self.verify:
            form.addRow("Растау коды *", self.code)
        form.addRow("Құпиясөз *", self.password)
        form.addRow("Растау *", self.password2)
        box.addLayout(form)
        self.error = _error_label()
        box.addWidget(self.error)
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(make_button("Болдырмау", on_click=self.reject))
        buttons.addWidget(make_button("Тіркелу", "primary", self.save))
        box.addLayout(buttons)

    def save(self):
        if self.password.text() != self.password2.text():
            self.error.setText("Құпиясөздер сәйкес келмейді.")
            return
        try:
            self.db.register_user(self.username.text(), self.full_name.text(),
                                  self.password.text(), self.email.text(), self.code.text())
        except ValueError as error:
            self.error.setText(str(error))
            return
        self.username_value = self.username.text().strip()
        self.password.clear()
        self.password2.clear()
        self.accept()


def _register_send_code(self):
    try:
        self.db.send_registration_code(self.email.text())
    except ValueError as error:
        self.error.setStyleSheet("color: #c81e3a;")
        self.error.setText(str(error))
        return
    self.error.setStyleSheet("color: #15803d;")
    self.error.setText("Код поштаға жіберілді. «Спам» қалтасын да тексеріңіз.")
    self.code.setFocus()


RegisterDialog.send_code = _register_send_code


class ForgotPasswordDialog(QDialog):
    """«Құпиясөзді ұмыттыңыз ба?»: код на почту → ввод кода и нового пароля."""

    def __init__(self, parent, db, login=""):
        super().__init__(parent)
        self.db = db
        self.username_value = ""
        self.setWindowTitle("Құпиясөзді қалпына келтіру")
        self.setMinimumWidth(460)
        box = QVBoxLayout(self)
        box.setContentsMargins(24, 20, 24, 20)
        box.addWidget(label("Құпиясөзді қалпына келтіру", "H1"))
        box.addWidget(label("1-қадам: логинді немесе поштаны енгізіп, код алыңыз. "
                            "2-қадам: хаттағы 6 таңбалы кодты және жаңа құпиясөзді енгізіңіз.",
                            "Sub", wrap=True))
        form = QFormLayout()
        self.login = QLineEdit(login, placeholderText="логин немесе name@mail.kz")
        row = QHBoxLayout()
        row.addWidget(self.login, 1)
        row.addWidget(make_button("Код жіберу", on_click=self.send_code))
        form.addRow("Логин / пошта", row)
        self.code = QLineEdit(placeholderText="6 сан")
        self.code.setMaxLength(6)
        self.new = _password_edit(f"кемінде {MIN_PASSWORD_LENGTH} таңба, әріп пен сан")
        self.new2 = _password_edit("қайталаңыз")
        form.addRow("Растау коды", self.code)
        form.addRow("Жаңа құпиясөз", self.new)
        form.addRow("Растау", self.new2)
        box.addLayout(form)
        self.info = label("", wrap=True)
        box.addWidget(self.info)
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(make_button("Болдырмау", on_click=self.reject))
        buttons.addWidget(make_button("Құпиясөзді өзгерту", "primary", self.save))
        box.addLayout(buttons)

    def _message(self, text, ok):
        self.info.setStyleSheet(f"color: {'#15803d' if ok else '#c81e3a'};")
        self.info.setText(text)

    def send_code(self):
        try:
            self.db.request_password_reset(self.login.text())
        except ValueError as error:
            self._message(str(error), False)
            return
        self._message("Егер мұндай тіркелгі болса, оның поштасына код жіберілді. "
                      f"Код {self.db.CODE_MINUTES} минут жарамды. «Спам» қалтасын да тексеріңіз.",
                      True)
        self.code.setFocus()

    def save(self):
        if self.new.text() != self.new2.text():
            self._message("Жаңа құпиясөздер сәйкес келмейді.", False)
            return
        try:
            self.username_value = self.db.reset_password_with_code(
                self.login.text(), self.code.text(), self.new.text())
        except ValueError as error:
            self._message(str(error), False)
            return
        for edit in (self.new, self.new2, self.code):
            edit.clear()
        self.accept()


class ProfileDialog(QDialog):
    """Жеке профиль: данные учётки, изменение имени и почты, смена пароля."""

    def __init__(self, parent, db):
        super().__init__(parent)
        self.db = db
        self.setWindowTitle("Жеке профиль")
        self.setMinimumWidth(480)
        p = db.get_profile()
        box = QVBoxLayout(self)
        box.setContentsMargins(24, 20, 24, 20)
        head = QHBoxLayout()
        avatar = QLabel("".join(part[0] for part in p["full_name"].split()[:2]).upper())
        avatar.setObjectName("Avatar")
        avatar.setFixedSize(48, 48)
        avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        avatar.setStyleSheet("border-radius: 24px; font-size: 16px;")
        head.addWidget(avatar)
        titles = QVBoxLayout()
        titles.addWidget(label(p["full_name"], "H1"))
        titles.addWidget(label(f"{p['role_title']} · {p['username']}", "Sub"))
        head.addLayout(titles, 1)
        box.addLayout(head)
        form = QFormLayout()
        form.setSpacing(10)
        self.full_name = QLineEdit(p["full_name"])
        self.email = QLineEdit(p["email"] or "", placeholderText="name@mail.kz")
        form.addRow("Аты-жөні *", self.full_name)
        form.addRow("Электрондық пошта", self.email)
        last = p["last_login"]
        form.addRow("Логин", label(p["username"], "Value"))
        form.addRow("Рөл", label(p["role_title"], "Value"))
        form.addRow("Қолжетімділік аймағы", label(p["scope"], "Value", wrap=True))
        form.addRow("Тіркелген күні", label(p["created_at"], "Value"))
        form.addRow("Соңғы кіру", label(last or "—", "Value"))
        box.addLayout(form)
        box.addWidget(label("Рөл мен аймақты тек әкімші өзгерте алады.", "Muted"))
        self.info = label("", wrap=True)
        box.addWidget(self.info)
        buttons = QHBoxLayout()
        buttons.addWidget(make_button("Құпиясөзді өзгерту", on_click=self.change_password))
        buttons.addStretch()
        buttons.addWidget(make_button("Жабу", on_click=self.reject))
        buttons.addWidget(make_button("Сақтау", "primary", self.save))
        box.addLayout(buttons)

    def change_password(self):
        if ChangePasswordDialog(self, self.db).exec() == QDialog.DialogCode.Accepted:
            self.info.setStyleSheet("color: #15803d;")
            self.info.setText("Құпиясөз өзгертілді.")

    def save(self):
        try:
            changed = self.db.update_profile(self.full_name.text(), self.email.text())
        except ValueError as error:
            self.info.setStyleSheet("color: #c81e3a;")
            self.info.setText(str(error))
            return
        if changed:
            self.accept()
        else:
            self.info.setStyleSheet("color: #64748b;")
            self.info.setText("Өзгеріс жоқ.")


class ChangePasswordDialog(QDialog):
    def __init__(self, parent, db, forced=False):
        super().__init__(parent)
        self.db = db
        self.setWindowTitle("Құпиясөзді өзгерту")
        self.setMinimumWidth(420)
        box = QVBoxLayout(self)
        box.setContentsMargins(24, 20, 24, 20)
        if forced:
            box.addWidget(label("Уақытша құпиясөзбен кірдіңіз. Жалғастыру үшін жаңа "
                                "құпиясөз орнатыңыз.", "Sub", wrap=True))
        form = QFormLayout()
        self.old = _password_edit()
        self.new = _password_edit(f"кемінде {MIN_PASSWORD_LENGTH} таңба, әріп пен сан")
        self.new2 = _password_edit()
        form.addRow("Ағымдағы құпиясөз", self.old)
        form.addRow("Жаңа құпиясөз", self.new)
        form.addRow("Растау", self.new2)
        box.addLayout(form)
        self.error = _error_label()
        box.addWidget(self.error)
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(make_button("Жүйеден шығу" if forced else "Болдырмау",
                                      on_click=self.reject))
        buttons.addWidget(make_button("Сақтау", "primary", self.save))
        box.addLayout(buttons)

    def save(self):
        if self.new.text() != self.new2.text():
            self.error.setText("Жаңа құпиясөздер сәйкес келмейді.")
            return
        problem = password_problem(self.new.text())
        if problem:
            self.error.setText(problem)
            return
        try:
            self.db.change_password(self.old.text(), self.new.text())
        except ValueError as error:
            self.error.setText(str(error))
            return
        for edit in (self.old, self.new, self.new2):
            edit.clear()
        self.accept()


class TempPasswordDialog(QDialog):
    """Временный пароль показывается один раз — при создании или сбросе."""

    def __init__(self, parent, username, password):
        super().__init__(parent)
        self.setWindowTitle("Уақытша құпиясөз")
        self.setMinimumWidth(420)
        box = QVBoxLayout(self)
        box.setContentsMargins(24, 20, 24, 20)
        box.addWidget(label(f"«{username}» тіркелгісінің уақытша құпиясөзі:", "CardTitle"))
        value = QLineEdit(password)
        value.setReadOnly(True)
        value.setStyleSheet("font-size: 18px; font-weight: 700; letter-spacing: 1px;")
        box.addWidget(value)
        box.addWidget(label("Құпиясөз тек осы терезеде көрсетіледі және ешқайда сақталмайды. "
                            "Пайдаланушы бірінші кіргенде оны өзгертуі керек.", "Muted", wrap=True))
        buttons = QHBoxLayout()
        buttons.addWidget(make_button(
            "Көшіру", on_click=lambda: QGuiApplication.clipboard().setText(password)))
        buttons.addStretch()
        buttons.addWidget(make_button("Дайын", "primary", self.accept))
        box.addLayout(buttons)
