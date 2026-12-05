"""Роли, права доступа, сессия пользователя и хеширование паролей.

Здесь собрана вся модель разграничения доступа:

* ROLES — шесть встроенных ролей (седьмой нет);
* PERMISSIONS — централизованный список разрешений;
* ROLE_PERMISSIONS — фиксированная матрица «роль → разрешения»;
* Session — вошедший пользователь, его права и область доступа.

Проверки выполняются в слое базы данных (database.Database.require),
интерфейс только скрывает недоступные кнопки.
"""
import base64
import hashlib
import hmac
import secrets
import string
from dataclasses import dataclass, field

# ------------------------------------------------------------------ роли
SUPERADMIN, ADMIN, ENGINEER, ANALYST, OPERATOR, AUDITOR, USER = (
    "superadmin", "admin", "engineer", "analyst", "operator", "auditor", "user")
ROLES = [SUPERADMIN, ADMIN, ENGINEER, ANALYST, OPERATOR, AUDITOR, USER]
# Роль, которую получает самостоятельно зарегистрированный пользователь
SELF_REGISTER_ROLE = USER

ROLE_TITLES = {
    SUPERADMIN: "Суперадмин",
    ADMIN: "Әкімші",
    ENGINEER: "Инженер",
    ANALYST: "Талдаушы",
    OPERATOR: "Оператор",
    AUDITOR: "Аудитор",
    USER: "Пайдаланушы",
}
ROLE_DESCRIPTIONS = {
    SUPERADMIN: "Бүкіл жүйеге және барлық нысандарға толық қолжетімділік",
    ADMIN: "Тағайындалған нысандардағы жабдық, тапсырмалар және пайдаланушылар",
    ENGINEER: "Телеметрия, ЖИ диагностикасы, тәуекел бағасы және ТО тапсырмалары",
    ANALYST: "Тек оқу: телеметрия, трендтер, тәуекелдер, талдамалық есептер",
    OPERATOR: "Мониторинг, көрсеткіш енгізу, ескертуді растау, өтінім жіберу",
    AUDITOR: "Тек оқу: жабдық, есептер және әрекеттер журналы",
    USER: "Қарапайым рөл (өзі тіркелген): тек тақта мен тізілімді қарау",
}
ROLE_SCOPE_TEXT = {
    SUPERADMIN: "Барлық нысандар",
    ADMIN: "Тағайындалған нысандар",
    ENGINEER: "Нысандар немесе жеке жабдық",
    ANALYST: "Нысандар немесе рұқсат етілген жабдық",
    OPERATOR: "Нысандар немесе ауысымдағы жабдық",
    AUDITOR: "Нысандар немесе рұқсат етілген жабдық",
    USER: "Әкімші тағайындаған нысандар немесе жабдық",
}
# Цвета бейджей ролей (фон, текст) в стиле приложения
ROLE_STYLE = {
    ROLE_TITLES[SUPERADMIN]: ("#f3e8ff", "#7e22ce"),
    ROLE_TITLES[ADMIN]: ("#e6edff", "#2f5fe8"),
    ROLE_TITLES[ENGINEER]: ("#e7f6ee", "#15803d"),
    ROLE_TITLES[ANALYST]: ("#e0f2fe", "#0369a1"),
    ROLE_TITLES[OPERATOR]: ("#ffedd9", "#c2610c"),
    ROLE_TITLES[AUDITOR]: ("#eceff4", "#475569"),
    ROLE_TITLES[USER]: ("#f1f5f9", "#334155"),
}

# Роли, которые Админ может назначать в своей области
ADMIN_ASSIGNABLE = [ENGINEER, ANALYST, OPERATOR, AUDITOR, USER]
# Роли, которым можно выдать доступ к отдельному оборудованию (кроме площадок)
EQUIPMENT_SCOPE_ROLES = [ENGINEER, ANALYST, OPERATOR, AUDITOR, USER]

# ----------------------------------------------------------- разрешения
# (код, описание, группа) — порядок задаёт строки матрицы на экране ролей
PERMISSION_LIST = [
    ("equipment.read", "Жабдық пен паспортты қарау", "Жабдық"),
    ("equipment.create", "Жабдық қосу және импорттау", "Жабдық"),
    ("equipment.edit", "Техникалық деректер мен шектерді өңдеу", "Жабдық"),
    ("equipment.state", "Техникалық күйін көрсету", "Жабдық"),
    ("equipment.archive", "Архивтеу / архивтен қайтару", "Жабдық"),
    ("equipment.delete", "Біржола жою", "Жабдық"),
    ("telemetry.read", "Телеметрия мен трендтерді қарау", "Телеметрия"),
    ("telemetry.add", "Өлшем (көрсеткіш) қосу", "Телеметрия"),
    ("telemetry.replace", "ЖИ сынақ сценарийін жүктеу", "Телеметрия"),
    ("diagnostics.run", "ЖИ диагностикасын іске қосу, ауытқуды тіркеу", "Диагностика"),
    ("risk.edit", "Тәуекел бағасын өңдеу және растау", "Диагностика"),
    ("alerts.ack", "Ескертуді алғанын растау", "Диагностика"),
    ("tasks.read", "ТО тапсырмаларын қарау", "Тапсырмалар"),
    ("tasks.request", "Инженерге өтінім / эскалация жіберу", "Тапсырмалар"),
    ("tasks.create", "ТО тапсырмасын құру", "Тапсырмалар"),
    ("tasks.edit", "ТО тапсырмасын өңдеу", "Тапсырмалар"),
    ("tasks.complete", "Тапсырма күйін өзгерту, орындалды деп белгілеу", "Тапсырмалар"),
    ("tasks.delete", "Тапсырманы жою", "Тапсырмалар"),
    ("reports.read", "Есептерді қарау", "Есептер"),
    ("reports.export", "Есептер мен деректерді экспорттау", "Есептер"),
    ("audit.read", "Әрекеттер журналын қарау", "Журнал"),
    ("audit.export", "Аудиторлық деректерді экспорттау", "Журнал"),
    ("users.read", "Пайдаланушылар тізімін қарау", "Пайдаланушылар"),
    ("users.manage", "Тіркелгі құру, өңдеу, өшіру, құпиясөзді қалпына келтіру", "Пайдаланушылар"),
    ("users.assign_admin", "Әкімші рөлін тағайындау", "Пайдаланушылар"),
    ("users.grant_superadmin", "Суперадмин рөлін тағайындау (қорғалған)", "Пайдаланушылар"),
    ("settings.manage", "Жүйе баптаулары және резервтік көшірме", "Жүйе"),
]
PERMISSIONS = {code: title for code, title, _ in PERMISSION_LIST}

_ALL = frozenset(PERMISSIONS)
ROLE_PERMISSIONS = {
    SUPERADMIN: _ALL,
    ADMIN: frozenset({
        "equipment.read", "equipment.create", "equipment.edit", "equipment.state",
        "equipment.archive", "telemetry.read",
        "tasks.read", "tasks.create", "tasks.edit", "tasks.complete", "tasks.delete",
        "reports.read", "reports.export", "users.read", "users.manage",
    }),
    ENGINEER: frozenset({
        "equipment.read", "equipment.state", "telemetry.read", "telemetry.add",
        "telemetry.replace", "diagnostics.run", "risk.edit", "alerts.ack",
        "tasks.read", "tasks.create", "tasks.edit", "tasks.complete", "reports.read",
    }),
    ANALYST: frozenset({
        "equipment.read", "telemetry.read", "tasks.read", "reports.read", "reports.export",
    }),
    OPERATOR: frozenset({
        "equipment.read", "telemetry.read", "telemetry.add", "alerts.ack",
        "tasks.read", "tasks.request",
    }),
    AUDITOR: frozenset({
        "equipment.read", "tasks.read", "reports.read", "reports.export",
        "audit.read", "audit.export",
    }),
    USER: frozenset({"equipment.read"}),
}
assert set(ROLE_PERMISSIONS) == set(ROLES)
assert all(p <= _ALL for p in ROLE_PERMISSIONS.values())


class PermissionDenied(ValueError):
    """Действие запрещено правами роли или областью доступа."""


class AuthError(ValueError):
    """Ошибка входа (неверный логин/пароль, блокировка и т. п.)."""


# ------------------------------------------------------------------ сессия
@dataclass(frozen=True)
class Session:
    user_id: int
    username: str
    full_name: str
    role: str
    sites: frozenset = field(default_factory=frozenset)
    equipment_ids: frozenset = field(default_factory=frozenset)

    @property
    def all_sites(self) -> bool:
        return self.role == SUPERADMIN

    @property
    def role_title(self) -> str:
        return ROLE_TITLES[self.role]

    def can(self, permission: str) -> bool:
        if permission not in PERMISSIONS:
            raise KeyError(f"Белгісіз рұқсат: {permission}")
        return permission in ROLE_PERMISSIONS[self.role]

    def assignable_roles(self):
        """Роли, которые этот пользователь может назначать обычным редактированием."""
        if self.role == SUPERADMIN:
            return [ADMIN, *ADMIN_ASSIGNABLE]
        if self.can("users.manage"):
            return list(ADMIN_ASSIGNABLE)
        return []


# --------------------------------------------------------------- пароли
_SCRYPT = (2 ** 14, 8, 1)             # n, r, p
_PBKDF2_ITERATIONS = 600_000
MIN_PASSWORD_LENGTH = 8


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def hash_password(password: str) -> str:
    """Хеш с солью: scrypt (или PBKDF2-SHA256, если scrypt недоступен)."""
    salt = secrets.token_bytes(16)
    data = password.encode("utf-8")
    if hasattr(hashlib, "scrypt"):
        n, r, p = _SCRYPT
        digest = hashlib.scrypt(data, salt=salt, n=n, r=r, p=p, dklen=32)
        return f"scrypt${n}${r}${p}${_b64(salt)}${_b64(digest)}"
    digest = hashlib.pbkdf2_hmac("sha256", data, salt, _PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${_PBKDF2_ITERATIONS}${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        parts = stored.split("$")
        data = password.encode("utf-8")
        if parts[0] == "scrypt":
            n, r, p = (int(x) for x in parts[1:4])
            salt, expected = base64.b64decode(parts[4]), base64.b64decode(parts[5])
            digest = hashlib.scrypt(data, salt=salt, n=n, r=r, p=p, dklen=len(expected))
        elif parts[0] == "pbkdf2_sha256":
            salt, expected = base64.b64decode(parts[2]), base64.b64decode(parts[3])
            digest = hashlib.pbkdf2_hmac("sha256", data, salt, int(parts[1]))
        else:
            return False
    except (ValueError, IndexError, TypeError):
        return False
    return hmac.compare_digest(digest, expected)


def password_problem(password: str):
    """Возвращает текст ошибки или None, если пароль подходит."""
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Құпиясөз кемінде {MIN_PASSWORD_LENGTH} таңбадан тұруы керек."
    if not any(c.isalpha() for c in password) or not any(c.isdigit() for c in password):
        return "Құпиясөзде әріп пен сан болуы керек."
    return None


def generate_temp_password(length=12) -> str:
    """Временный пароль: буквы и цифры без похожих символов (0/O, 1/l)."""
    alphabet = "".join(c for c in string.ascii_letters + string.digits if c not in "0O1lI")
    while True:
        value = "".join(secrets.choice(alphabet) for _ in range(length))
        if password_problem(value) is None:
            return value
