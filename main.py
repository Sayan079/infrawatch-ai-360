"""InfraWatch AI 360 — точка входа.

Главное окно: постоянное левое меню, верхняя панель с поиском и четыре
раздела (панель мониторинга, реестр, ИИ-диагностика, план ТО и отчёты).

Запуск:  python main.py
"""
import os
import sys
from datetime import date

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QMainWindow, QMessageBox, QPushButton, QStackedWidget, QVBoxLayout, QWidget,
)

from ai_engine import AIEngine
from app_logging import setup_logging, get_logger
from auth import PermissionDenied
from database import Database
from ui.dashboard import DashboardPage
from ui.diagnostics import DiagnosticsPage
from ui.planner import PlannerPage
from ui.registry import RegistryPage
from ui.login import ChangePasswordDialog, FirstRunDialog, LoginDialog, ProfileDialog
from ui.styles import APP_QSS
from ui.users import UsersPage
from ui.widgets import label, make_button

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "infrawatch.db")
logger = get_logger("main")

NAV_ITEMS = [
    ("Бақылау тақтасы", "Инфрақұрылымды шолу"),
    ("Жабдықтар тізілімі", "Жабдықтар тізілімі"),
    ("ЖИ диагностикасы", "ЖИ диагностикасы"),
    ("Қызмет көрсету жоспары\nжәне есептер", "Қызмет көрсету жоспары және есептер"),
    ("Пайдаланушылар\nмен рөлдер", "Пайдаланушылар мен рөлдер"),
]
DASHBOARD, REGISTRY, DIAGNOSTICS, PLANNER, USERS = range(5)
# Какие права нужны, чтобы раздел появился в меню (достаточно любого из списка)
NAV_PERMISSIONS = [("equipment.read",), ("equipment.read",), ("telemetry.read",),
                   ("tasks.read", "reports.read"), ("users.read", "audit.read")]


class MainWindow(QMainWindow):
    logged_out = Signal()

    def __init__(self, db, ai):
        super().__init__()
        self.setWindowTitle(f"InfraWatch AI 360 · {db.session.full_name}")
        self.resize(1440, 900)
        self.setMinimumSize(1200, 720)

        self.db = db                    # общая база, в db.session — вошедший пользователь
        self.ai = ai
        self._logging_out = False
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)

        root = QWidget()
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._build_sidebar())

        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)
        right.addWidget(self._build_topbar())

        self.dashboard = DashboardPage(self.db)
        self.registry = RegistryPage(self.db)
        self.diagnostics = DiagnosticsPage(self.db, self.ai)
        self.planner = PlannerPage(self.db)
        self.users = UsersPage(self.db)
        self.stack = QStackedWidget()
        for page in (self.dashboard, self.registry, self.diagnostics, self.planner, self.users):
            self.stack.addWidget(page)
        right.addWidget(self.stack, 1)
        layout.addLayout(right, 1)
        self.setCentralWidget(root)

        # Переходы между разделами (навигационная карта из концепции)
        self.dashboard.open_equipment.connect(self.show_passport)
        self.dashboard.plan_task.connect(self.new_task)
        self.registry.open_diagnostics.connect(self.show_diagnostics)
        self.registry.create_task.connect(self.new_task)
        self.diagnostics.open_equipment.connect(self.show_passport)
        self.diagnostics.create_task.connect(self.new_task)

        self.go(next(i for i in range(len(NAV_ITEMS)) if self.allowed(i)))

    def allowed(self, index) -> bool:
        return any(self.db.can(p) for p in NAV_PERMISSIONS[index])

    # ------------------------------------------------------ левое меню
    def _build_sidebar(self):
        sidebar = QWidget()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(250)
        box = QVBoxLayout(sidebar)
        box.setContentsMargins(14, 20, 14, 18)
        box.setSpacing(4)

        brand = QHBoxLayout()
        logo = QLabel("I")
        logo.setObjectName("Logo")
        logo.setFixedSize(34, 34)
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        names = QVBoxLayout()
        names.setSpacing(0)
        names.addWidget(label("InfraWatch AI 360", "Brand"))
        names.addWidget(label("ИНФРАҚҰРЫЛЫМДЫ БАҚЫЛАУ", "BrandSub"))
        brand.addWidget(logo)
        brand.addLayout(names, 1)
        box.addLayout(brand)
        box.addSpacing(24)
        box.addWidget(label("НЕГІЗГІ БӨЛІМДЕР", "Section"))
        box.addSpacing(4)

        self.nav = QButtonGroup(self)
        for index, (title, _) in enumerate(NAV_ITEMS):
            button = QPushButton(title)
            button.setObjectName("Nav")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setToolTip(title.replace("\n", " "))
            button.clicked.connect(lambda _=False, i=index: self.go(i))
            self.nav.addButton(button, index)
            button.setVisible(self.allowed(index))
            box.addWidget(button)
        box.addStretch()

        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setStyleSheet("color: #e3e8f1;")
        box.addWidget(line)
        status = label("●  Дерекқорға қосылды")
        status.setStyleSheet("color: #15803d; font-weight: 600; padding: 8px 4px;")
        status.setToolTip(DB_PATH)
        box.addWidget(status)

        session = self.db.session
        profile = QHBoxLayout()
        initials = "".join(part[0] for part in session.full_name.split()[:2]).upper()
        avatar = QLabel(initials)
        avatar.setObjectName("Avatar")
        avatar.setFixedSize(32, 32)
        avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        who = QVBoxLayout()
        who.setSpacing(0)
        self.avatar = avatar
        user = label(session.full_name)
        self.user_label = user
        user.setStyleSheet("font-weight: 700;")
        user.setToolTip(session.username)
        who.addWidget(user)
        who.addWidget(label(f"{session.role_title} · {session.username}", "Muted"))
        profile.addWidget(avatar)
        profile.addLayout(who, 1)
        box.addLayout(profile)
        account = QHBoxLayout()
        account.addWidget(make_button("Профиль", "link", self.open_profile))
        account.addStretch()
        account.addWidget(make_button("Шығу", "link", self.logout))
        box.addLayout(account)
        return sidebar

    def change_password(self):
        ChangePasswordDialog(self, self.db).exec()

    def open_profile(self):
        if ProfileDialog(self, self.db).exec() == ProfileDialog.DialogCode.Accepted:
            name = self.db.session.full_name
            self.user_label.setText(name)
            self.avatar.setText("".join(part[0] for part in name.split()[:2]).upper())
            self.setWindowTitle(f"InfraWatch AI 360 · {name}")

    def logout(self):
        logger.info("User session ended")
        self._logging_out = True
        self.close()

    # --------------------------------------------------- верхняя панель
    def _build_topbar(self):
        bar = QWidget()
        bar.setObjectName("TopBar")
        bar.setFixedHeight(64)
        box = QHBoxLayout(bar)
        box.setContentsMargins(32, 0, 32, 0)
        self.top_title = label("", "TopTitle")
        box.addWidget(self.top_title, 1)
        self.search = QLineEdit()
        self.search.setObjectName("Search")
        self.search.setPlaceholderText("Жабдықты немесе кодты іздеу (Enter)")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(340)
        self.search.returnPressed.connect(self.global_search)
        box.addWidget(self.search)
        box.addSpacing(12)
        box.addWidget(label("Бүгін: " + date.today().strftime("%d.%m.%Y"), "Sub"))
        return bar

    # --------------------------------------------------------- навигация
    def go(self, index):
        """Переключает раздел и обновляет его данные из базы."""
        if not self.allowed(index):
            QMessageBox.warning(self, "Рұқсат жоқ", "Бұл бөлімге рұқсатыңыз жоқ.")
            return
        self.nav.button(index).setChecked(True)
        self.top_title.setText(NAV_ITEMS[index][1])
        self.stack.setCurrentIndex(index)
        self.stack.currentWidget().refresh()

    def global_search(self):
        text = self.search.text().strip()
        if not self.allowed(REGISTRY):
            return
        self.go(REGISTRY)
        self.registry.show_list(search=text)

    def show_passport(self, eid):
        self.go(REGISTRY)
        self.registry.show_passport(eid)

    def show_diagnostics(self, eid):
        self.go(DIAGNOSTICS)
        self.diagnostics.select_equipment(eid)

    def new_task(self, eid, work_type=""):
        self.go(PLANNER)
        self.planner.open_task_dialog(eid=eid, work_type=work_type)

    def closeEvent(self, event):
        self.db.logout()                # выход пишется в журнал; сессия очищается
        super().closeEvent(event)
        if self._logging_out:
            QTimer.singleShot(0, self.logged_out.emit)   # снова окно входа
        else:
            QApplication.instance().quit()


def handle_error(exc_type, exc, tb):
    """Log unexpected errors without exposing secret values."""

    if issubclass(exc_type, PermissionDenied):
        logger.warning("Permission denied")
        QMessageBox.warning(None, "Рұқсат жоқ", str(exc))
        return

    logger.error(
        "Unexpected application error",
        exc_info=(exc_type, exc, tb)
    )

    if QApplication.instance() is not None:
        QMessageBox.critical(
            None,
            "Қате",
            "Күтпеген қате орын алды.\\n\\n"
            "Толық мәлімет logs/infrawatch.log файлына жазылды."
        )


def main():
    setup_logging(BASE_DIR)
    logger.info("Application started")
    sys.excepthook = handle_error
    app = QApplication(sys.argv)
    app.setApplicationName("InfraWatch AI 360")
    app.setStyleSheet(APP_QSS)
    app.setQuitOnLastWindowClosed(False)
    db = Database(DB_PATH)          # создаёт/мигрирует таблицы и тестовые записи
    ai = AIEngine()                 # обучает модель машинного обучения
    logger.info("Database and AI engine initialized")
    state = {}

    def login():
        """Окно входа (и мастер первого Суперадмина). Без входа интерфейс не открывается."""
        username = ""
        if not db.has_active_users():
            wizard = FirstRunDialog(db)
            if wizard.exec() != FirstRunDialog.DialogCode.Accepted:
                app.quit()
                return
            username = wizard.username_value
        dialog = LoginDialog(db, username)
        if dialog.exec() != LoginDialog.DialogCode.Accepted:
            app.quit()
            return
        if dialog.must_change and ChangePasswordDialog(None, db, forced=True).exec() \
                != ChangePasswordDialog.DialogCode.Accepted:
            db.logout()
            login()
            return
        window = MainWindow(db, ai)
        window.logged_out.connect(login)
        state["window"] = window
        window.show()
        logger.info("User session started")

    login()
    code = app.exec() if state.get("window") else 0
    db.close()
    logger.info("Application stopped")
    sys.exit(code)


if __name__ == "__main__":
    main()
