"""Работа с базой данных SQLite.

При первом запуске автоматически создаются таблицы и добавляются
10 тестовых записей (P-204 … G-033) с телеметрией, аномалиями и задачами ТО.
Даты хранятся в формате ISO (ГГГГ-ММ-ДД), на экране — ДД.ММ.ГГГГ.
"""
import random
import re
import secrets
import sqlite3
from datetime import date, datetime, timedelta

from auth import (
    SELF_REGISTER_ROLE, ADMIN, ADMIN_ASSIGNABLE, EQUIPMENT_SCOPE_ROLES, ROLE_TITLES, ROLES, SUPERADMIN,
    AuthError, PermissionDenied, Session, generate_temp_password, hash_password,
    password_problem, verify_password,
)
import mailer
from app_logging import get_logger

logger = get_logger("database")
from decision import risk_level, risk_score

SYSTEM_USER = "Жүйе"                 # автор записей журнала без вошедшего пользователя
USERNAME_RE = re.compile(r"^[A-Za-z0-9._-]{3,32}$")
DEFAULT_SETTINGS = {"max_failed_attempts": "5", "lock_minutes": "15"}
FLAG_SETTINGS = {"login_2fa": "1"}            # вход по коду из письма (1 — включён)
SETTING_LABELS = {"max_failed_attempts": "Қате кіру әрекеттерінің шегі",
                  "lock_minutes": "Бұғаттау уақыты, минут"}
TASK_KINDS = {"maintenance": "ТО", "request": "Өтінім"}

STATUSES = ["Желіде", "Ескерту", "Байланыс жоқ"]
TASK_STATUSES = ["Жоспарланған", "Орындалуда", "Аяқталды"]
EQUIPMENT_TYPES = [
    "Сорғы", "Компрессор", "Клапан", "Жылу алмастырғыш", "Электрқозғалтқыш",
    "Сүзгі", "Датчик", "Жетек", "Генератор",
]

# Поля оборудования, которые вводит пользователь
EQUIPMENT_FIELDS = [
    "code", "name", "type", "site", "manufacturer", "model", "serial",
    "install_date", "p_min", "p_max", "t_min", "t_max", "status",
    "prob", "impact", "last_service", "next_service", "responsible",
    "note", "doc_path",
]

FIELD_LABELS = {
    "code": "Тіркеу коды", "name": "Атауы", "type": "Түрі", "site": "Нысан",
    "manufacturer": "Өндіруші", "model": "Үлгісі", "serial": "Сериялық нөмір",
    "install_date": "Орнатылған күні", "p_min": "Қысым min", "p_max": "Қысым max",
    "t_min": "Темп. min", "t_max": "Темп. max", "status": "Күйі",
    "prob": "Ықтималдық (P)", "impact": "Әсер (I)",
    "last_service": "Соңғы ТО", "next_service": "Келесі ТО",
    "responsible": "Жауапты маман", "note": "Ескерту", "doc_path": "Құжат",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS equipment (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    code          TEXT NOT NULL UNIQUE,
    name          TEXT NOT NULL,
    type          TEXT NOT NULL,
    site          TEXT NOT NULL,
    manufacturer  TEXT DEFAULT '',
    model         TEXT DEFAULT '',
    serial        TEXT DEFAULT '',
    install_date  TEXT DEFAULT '',
    p_min         REAL NOT NULL DEFAULT 0,
    p_max         REAL NOT NULL DEFAULT 10,
    t_min         REAL NOT NULL DEFAULT 0,
    t_max         REAL NOT NULL DEFAULT 100,
    status        TEXT NOT NULL DEFAULT 'Желіде',
    prob          INTEGER NOT NULL DEFAULT 1,
    impact        INTEGER NOT NULL DEFAULT 1,
    risk_level    TEXT NOT NULL DEFAULT 'Төмен',
    last_service  TEXT DEFAULT '',
    next_service  TEXT DEFAULT '',
    responsible   TEXT DEFAULT '',
    note          TEXT DEFAULT '',
    doc_path      TEXT DEFAULT '',
    archived      INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS telemetry (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    equipment_id  INTEGER NOT NULL REFERENCES equipment(id) ON DELETE CASCADE,
    ts            TEXT NOT NULL,
    pressure      REAL NOT NULL,
    temperature   REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS ai_analysis_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    equipment_id INTEGER NOT NULL
        REFERENCES equipment(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    risk_level TEXT NOT NULL,
    prob_score INTEGER NOT NULL
        CHECK(prob_score BETWEEN 1 AND 5),
    probabilities TEXT NOT NULL,
    measurements INTEGER NOT NULL,
    out_count INTEGER NOT NULL,
    anomaly_count INTEGER NOT NULL,
    forecast TEXT NOT NULL,
    explanation TEXT NOT NULL,
    recommendation TEXT NOT NULL,
    overdue INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_ai_history_equipment
ON ai_analysis_history(equipment_id, id DESC);

CREATE TABLE IF NOT EXISTS anomalies (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    equipment_id  INTEGER NOT NULL REFERENCES equipment(id) ON DELETE CASCADE,
    ts            TEXT NOT NULL,
    sign          TEXT NOT NULL,
    change        TEXT DEFAULT '',
    level         TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    equipment_id  INTEGER NOT NULL REFERENCES equipment(id) ON DELETE CASCADE,
    work_type     TEXT NOT NULL,
    assignee      TEXT NOT NULL,
    due_date      TEXT NOT NULL,
    due_time      TEXT DEFAULT '09:00',
    priority      TEXT NOT NULL DEFAULT 'Орташа',
    status        TEXT NOT NULL DEFAULT 'Жоспарланған',
    note          TEXT DEFAULT '',
    completed_at  TEXT DEFAULT '',
    created_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    equipment_id  INTEGER,
    code          TEXT NOT NULL,
    ts            TEXT NOT NULL,
    user          TEXT NOT NULL,
    action        TEXT NOT NULL,
    details       TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_telemetry_eq ON telemetry(equipment_id, ts);
CREATE INDEX IF NOT EXISTS idx_tasks_date ON tasks(due_date);

CREATE TABLE IF NOT EXISTS users (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    username              TEXT NOT NULL UNIQUE COLLATE NOCASE,
    full_name             TEXT NOT NULL,
    role                  TEXT NOT NULL,
    password_hash         TEXT NOT NULL,
    must_change_password  INTEGER NOT NULL DEFAULT 1,
    is_active             INTEGER NOT NULL DEFAULT 1,
    failed_attempts       INTEGER NOT NULL DEFAULT 0,
    locked_until          TEXT DEFAULT '',
    last_login            TEXT DEFAULT '',
    created_by            INTEGER,
    created_at            TEXT NOT NULL,
    updated_at            TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS user_sites (
    user_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    site     TEXT NOT NULL,
    PRIMARY KEY (user_id, site)
);
CREATE TABLE IF NOT EXISTS user_equipment (
    user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    equipment_id  INTEGER NOT NULL REFERENCES equipment(id) ON DELETE CASCADE,
    PRIMARY KEY (user_id, equipment_id)
);
CREATE TABLE IF NOT EXISTS email_codes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    purpose     TEXT NOT NULL,              -- login / reset / register
    user_id     INTEGER,
    email       TEXT NOT NULL,
    code_hash   TEXT NOT NULL,
    expires_at  TEXT NOT NULL,
    attempts    INTEGER NOT NULL DEFAULT 0,
    used        INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS password_resets (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    code_hash   TEXT NOT NULL,
    expires_at  TEXT NOT NULL,
    attempts    INTEGER NOT NULL DEFAULT 0,
    used        INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
);
"""

# Столбцы, добавленные в существующие таблицы (миграция старой базы без потери данных)
MIGRATIONS = {
    "audit_log": [("user_id", "INTEGER"), ("entity", "TEXT DEFAULT 'equipment'"),
                  ("entity_id", "INTEGER"), ("before_value", "TEXT DEFAULT ''"),
                  ("after_value", "TEXT DEFAULT ''")],
    "anomalies": [("ack_by", "TEXT DEFAULT ''"), ("ack_at", "TEXT DEFAULT ''")],
    "tasks": [("kind", "TEXT NOT NULL DEFAULT 'maintenance'"), ("created_by", "INTEGER")],
    "users": [("pending", "INTEGER NOT NULL DEFAULT 0"), ("email", "TEXT DEFAULT ''")],
}

# 10 стартовых записей из концепции проекта.
# code, name, type, site, manufacturer, model, serial, install_date,
# p_min, p_max, t_min, t_max, status, P, I, last_service, next_service,
# responsible, профиль телеметрии, канал отклонения
SEED_EQUIPMENT = [
    ("P-204", "Сорғы агрегаты", "Сорғы", "Қарағанды №2", "Grundfos", "CR 64-3",
     "SN-204-8831", "2022-06-18", 4.0, 8.5, 15, 95, "Желіде", 5, 4,
     "2026-10-14", "2026-11-20", "А. Сәрсенова", "critical", "p"),
    ("T-018", "Жылу алмастырғыш", "Жылу алмастырғыш", "Алматы орталық", "Alfa Laval",
     "M10-BFG", "SN-018-4410", "2021-03-12", 2.0, 6.0, 40, 110, "Желіде", 4, 3,
     "2026-10-02", "2026-11-18", "Б. Нұрланов", "high", "t"),
    ("C-012", "Компрессор", "Компрессор", "Астана №1", "Atlas Copco", "GA 37",
     "SN-012-7702", "2020-09-05", 6.0, 10.0, 20, 90, "Ескерту", 3, 3,
     "2026-09-24", "2026-11-08", "Д. Қасымов", "drift", "p"),
    ("V-106", "Реттеу клапаны", "Клапан", "Ақтөбе стансасы", "Samson", "3241",
     "SN-106-1529", "2023-02-20", 3.0, 7.0, 10, 80, "Желіде", 2, 2,
     "2026-09-12", "2026-12-26", "Е. Тұрсынов", "normal", "p"),
    ("P-118", "Қысым сорғысы", "Сорғы", "Павлодар №3", "Wilo", "Helix V 1605",
     "SN-118-3317", "2023-08-01", 5.0, 9.0, 15, 85, "Желіде", 1, 3,
     "2026-08-18", "2026-12-18", "А. Сәрсенова", "normal", "p"),
    ("M-039", "Электрқозғалтқыш", "Электрқозғалтқыш", "Шымкент №1", "Siemens",
     "1LE1503", "SN-039-9026", "2019-11-15", 1.0, 3.0, 20, 100, "Желіде", 2, 3,
     "2026-08-10", "2026-12-10", "Б. Нұрланов", "normal", "t"),
    ("F-221", "Сүзгі қондырғысы", "Сүзгі", "Қостанай №2", "Pall", "HC8314",
     "SN-221-6105", "2024-01-10", 2.0, 5.0, 10, 60, "Желіде", 1, 2,
     "2026-08-06", "2027-01-06", "Д. Қасымов", "normal", "p"),
    ("T-044", "Температура датчигі", "Датчик", "Атырау №4", "Endress+Hauser",
     "iTHERM TM131", "SN-044-2283", "2022-10-03", 1.0, 4.0, -20, 120, "Ескерту", 3, 4,
     "2026-07-03", "2026-11-14", "Е. Тұрсынов", "spikes", "t"),
    ("K-052", "Кран жетегі", "Жетек", "Өскемен №1", "AUMA", "SA 10.2",
     "SN-052-5574", "2021-06-21", 4.0, 8.0, 5, 70, "Желіде", 2, 4,
     "2026-06-21", "2026-11-21", "А. Сәрсенова", "normal", "p"),
    ("G-033", "Генератор", "Генератор", "Тараз №2", "Cummins", "C150D5",
     "SN-033-1198", "2020-04-09", 2.0, 5.5, 30, 105, "Желіде", 1, 4,
     "2026-06-18", "2027-01-18", "Б. Нұрланов", "normal", "t"),
]

# code, признак, изменение, уровень, сколько минут назад
SEED_ANOMALIES = [
    ("P-204", "Діріл қалыптан жоғары", "+18,4 %", "Сыни", 12),
    ("T-018", "Температура ауытқуы", "+6,2 °C", "Жоғары", 29),
    ("C-012", "Қысым ауытқуы", "−4,1 %", "Орташа", 46),
    ("V-106", "Ағын ауытқуы", "+2,8 %", "Төмен", 62),
]

# code, работа, исполнитель, дата, время, приоритет, статус
SEED_TASKS = [
    ("P-204", "Дірілді тексеру", "А. Сәрсенова", "2026-11-20", "09:00", "Сыни", "Жоспарланған"),
    ("T-018", "Жылу алмастырғышты шаю", "Б. Нұрланов", "2026-11-18", "09:00", "Жоғары", "Жоспарланған"),
    ("C-012", "Майлау және қарап шығу", "Д. Қасымов", "2026-11-08", "09:00", "Орташа", "Жоспарланған"),
    ("T-044", "Датчикті калибрлеу", "Е. Тұрсынов", "2026-11-14", "10:00", "Жоғары", "Орындалуда"),
    ("M-039", "Қозғалтқышты сынау", "Б. Нұрланов", "2026-11-25", "09:00", "Орташа", "Жоспарланған"),
    ("V-106", "Клапанды калибрлеу", "Е. Тұрсынов", "2026-11-27", "09:00", "Төмен", "Жоспарланған"),
    ("P-204", "Жоспарлы қызмет көрсету", "А. Сәрсенова", "2026-10-14", "09:00", "Орташа", "Аяқталды"),
    ("T-018", "Жоспарлы қызмет көрсету", "Б. Нұрланов", "2026-10-02", "09:00", "Орташа", "Аяқталды"),
]

# Сценарии телеметрии (используются для тестовых данных и проверки ИИ)
PROFILES = {
    "normal": "Қалыпты жұмыс",
    "drift": "Шекке баяу жақындау",
    "high": "Шектен шығу",
    "spikes": "Кенет секірулер",
    "critical": "Сыни өсу",
}


# ------------------------------------------------------------ помощники

def to_display(iso: str) -> str:
    """'2026-11-20' → '20.11.2026' (пустая строка остаётся пустой)."""
    if not iso:
        return ""
    try:
        return datetime.strptime(iso[:10], "%Y-%m-%d").strftime("%d.%m.%Y")
    except ValueError:
        return iso


def to_iso(text: str):
    """'20.11.2026' → '2026-11-20'. Возвращает None, если дата неверная."""
    try:
        return datetime.strptime(text.strip(), "%d.%m.%Y").strftime("%Y-%m-%d")
    except (ValueError, AttributeError):
        return None


def now_ts() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def generate_series(profile, p_min, p_max, t_min, t_max, seed, n=48, channel="p"):
    """Генерирует n пар (давление, температура) по выбранному сценарию.

    Сначала строится ряд в нормированном виде (0 — нижняя граница,
    1 — верхняя), затем он переводится в реальные единицы.
    """
    rng = random.Random(str(seed))

    def normal_series():
        center = rng.uniform(0.40, 0.60)
        return [center + rng.gauss(0, 0.03) for _ in range(n)]

    main = normal_series()
    start = rng.uniform(0.45, 0.60)
    if profile == "drift":
        main = [start + (0.93 - start) * i / (n - 1) + rng.gauss(0, 0.02) for i in range(n)]
    elif profile == "high":
        main = [start + (1.08 - start) * i / (n - 1) + rng.gauss(0, 0.025) for i in range(n)]
    elif profile == "spikes":
        for i in rng.sample(range(n * 2 // 3, n), 5):
            main[i] = rng.uniform(1.06, 1.18)
    elif profile == "critical":
        knee = 0.55
        main = []
        for i in range(n):
            x = i / (n - 1)
            if x < knee:
                value = start + (1.0 - start) * x / knee
            else:
                value = 1.0 + 0.28 * (x - knee) / (1 - knee)
            main.append(value + rng.gauss(0, 0.03))
    other = normal_series()
    p_norm, t_norm = (main, other) if channel == "p" else (other, main)
    return [
        (round(p_min + pn * (p_max - p_min), 2), round(t_min + tn * (t_max - t_min), 1))
        for pn, tn in zip(p_norm, t_norm)
    ]




def mask_email(email: str) -> str:
    """a.sarsenova@mail.kz → a***@mail.kz (для журнала и подсказок)."""
    name, _, domain = (email or "").partition("@")
    return f"{name[:1]}***@{domain}" if domain else ""


def ts_seconds(moment=None) -> str:
    return (moment or datetime.now()).strftime("%Y-%m-%d %H:%M:%S")


# ----------------------------------------------------------------- база

class Database:
    """Все операции с SQLite собраны в одном классе.

    Права проверяются здесь, а не только в интерфейсе. Атрибут ``session``
    — вошедший пользователь. ``session = None`` означает служебный режим
    (создание базы, стартовые данные, автотесты): он не используется после
    входа в приложение.
    """

    CODE_MINUTES = 10             # срок действия кода из письма
    CODE_ATTEMPTS = 5             # попыток ввода кода

    def __init__(self, path="infrawatch.db"):
        self.path = path
        self.session = None
        self.pending_login = None     # uid, ожидающий код подтверждения входа
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA)
        self._migrate()
        self.conn.commit()
        self.seed_if_empty()

    def close(self):
        self.conn.close()

    def _migrate(self):
        """Добавляет недостающие столбцы в старую базу; данные не теряются."""
        for table, columns in MIGRATIONS.items():
            have = {r["name"] for r in self.conn.execute(f"PRAGMA table_info({table})")}
            for name, ddl in columns:
                if name not in have:
                    self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")
        for key, value in {**DEFAULT_SETTINGS, **FLAG_SETTINGS}.items():
            self.conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                              (key, value))

    # ------------------------------------------------------ права доступа
    def can(self, permission: str) -> bool:
        return self.session is None or self.session.can(permission)

    def require(self, permission: str, what=""):
        """Центральная проверка права. Отказ пишется в журнал и показывается пользователю."""
        if self.can(permission):
            return
        from auth import PERMISSIONS
        title = PERMISSIONS.get(permission, permission)
        self.add_log(None, what or permission, "Рұқсат жоқ",
                     f"{self.session.role_title}: «{title}» ({permission})", entity="auth")
        raise PermissionDenied(f"Сіздің рөліңізге бұл әрекетке рұқсат жоқ:\n«{title}».")

    def _scope_sql(self, alias="e"):
        """Условие области доступа для таблицы оборудования (alias)."""
        s = self.session
        if s is None or s.all_sites:
            return "", []
        conds, params = [], []
        if s.sites:
            conds.append(f"{alias}.site IN ({', '.join('?' * len(s.sites))})")
            params += sorted(s.sites)
        if s.equipment_ids:
            conds.append(f"{alias}.id IN ({', '.join('?' * len(s.equipment_ids))})")
            params += sorted(s.equipment_ids)
        if not conds:
            return " AND 0", []
        return " AND (" + " OR ".join(conds) + ")", params

    def _raw_equipment(self, eid):
        return self.conn.execute("SELECT * FROM equipment WHERE id = ?", (eid,)).fetchone()

    def in_scope(self, eid) -> bool:
        scope, params = self._scope_sql()
        return self.conn.execute(
            f"SELECT 1 FROM equipment e WHERE e.id = ?{scope}", [eid, *params]).fetchone() is not None

    def _require_scope(self, eid):
        if not self.in_scope(eid):
            eq = self._raw_equipment(eid)
            self.add_log(None, eq["code"] if eq else str(eid), "Рұқсат жоқ",
                         "Қолжетімділік аймағынан тыс жабдық", entity="auth")
            raise PermissionDenied("Бұл жабдық сіздің қолжетімділік аймағыңызға кірмейді.")

    def _require_site(self, site):
        s = self.session
        if s is not None and not s.all_sites and site not in s.sites:
            self.add_log(None, site, "Рұқсат жоқ", "Аймақтан тыс нысан", entity="auth")
            raise PermissionDenied(f"«{site}» нысаны сіздің аймағыңызға кірмейді.")

    def scoped_ids(self, include_archived=True):
        return {r["id"] for r in self.list_equipment(include_archived=include_archived)}

    # ------------------------------------------------- стартовые данные
    def seed_if_empty(self):
        if self.conn.execute("SELECT COUNT(*) FROM equipment").fetchone()[0]:
            return
        now = datetime.now().replace(second=0, microsecond=0)
        ids = {}
        for row in SEED_EQUIPMENT:
            data = dict(zip(EQUIPMENT_FIELDS[:18], row[:18]))
            eid = self.add_equipment(data, log=False)
            ids[row[0]] = eid
            self.replace_telemetry(eid, row[18], channel=row[19], now=now)
        for code, sign, change, level, minutes in SEED_ANOMALIES:
            ts = (now - timedelta(minutes=minutes)).strftime("%Y-%m-%d %H:%M")
            self.add_anomaly(ids[code], sign, change, level, ts)
        for code, work, who, due, time_, priority, status in SEED_TASKS:
            self.add_task({
                "equipment_id": ids[code], "work_type": work, "assignee": who,
                "due_date": due, "due_time": time_, "priority": priority,
                "status": status, "note": "",
                "completed_at": due if status == "Аяқталды" else "",
            }, log=False)

    # ------------------------------------------------------ оборудование
    def list_equipment(self, search="", site="", type_="", status="", risk="",
                       include_archived=False, maintenance="",
                       sort_by="id", descending=False):
        """Список оборудования в области доступа пользователя, с поиском и фильтрами."""
        if not self.can("equipment.read"):
            return []
        scope, params = self._scope_sql()
        sql = "SELECT * FROM equipment e WHERE 1=1" + scope
        if not include_archived:
            sql += " AND archived = 0"
        for column, value in (("site", site), ("type", type_),
                              ("status", status), ("risk_level", risk)):
            if value:
                sql += f" AND {column} = ?"
                params.append(value)
        rows = self.conn.execute(sql + " ORDER BY id", params).fetchall()
        # Поиск делаем в Python: LIKE в SQLite не умеет игнорировать
        # регистр кириллицы и казахских букв.
        needle = search.strip().casefold()
        if needle:
            rows = [r for r in rows if any(
                needle in str(r[col]).casefold()
                for col in (
                    "code", "name", "site", "type",
                    "serial", "manufacturer", "model",
                    "responsible", "note"
                ))]
        today = date.today().isoformat()
        soon = (date.today() + timedelta(days=7)).isoformat()

        if maintenance == "overdue":
            rows = [
                r for r in rows
                if r["next_service"]
                and r["next_service"] < today
            ]
        elif maintenance == "upcoming":
            rows = [
                r for r in rows
                if r["next_service"]
                and today <= r["next_service"] <= soon
            ]
        elif maintenance == "scheduled":
            rows = [
                r for r in rows
                if r["next_service"]
                and r["next_service"] > soon
            ]
        elif maintenance == "unscheduled":
            rows = [
                r for r in rows
                if not r["next_service"]
            ]

        sort_keys = {
            "id": lambda r: r["id"],
            "code": lambda r: r["code"].casefold(),
            "name": lambda r: r["name"].casefold(),
            "site": lambda r: r["site"].casefold(),
            "status": lambda r: (
                "Архив" if r["archived"] else r["status"]
            ).casefold(),
            "risk": lambda r: r["prob"] * r["impact"],
            "last_service": lambda r: r["last_service"] or "",
            "next_service": lambda r: r["next_service"] or ""
        }

        if sort_by not in sort_keys:
            raise ValueError("Unsupported equipment sort field")

        return sorted(
            rows,
            key=sort_keys[sort_by],
            reverse=descending
        )

    def get_equipment(self, eid):
        """Запись оборудования или None, если её нет или она вне области доступа."""
        if eid is None or not self.can("equipment.read") or not self.in_scope(eid):
            return None
        return self._raw_equipment(eid)

    def code_exists(self, code, exclude_id=None) -> bool:
        row = self.conn.execute(
            "SELECT id FROM equipment WHERE UPPER(code) = UPPER(?)", (code.strip(),)).fetchone()
        return row is not None and row["id"] != exclude_id

    def distinct_values(self, column):
        if column not in ("site", "type", "responsible"):
            raise ValueError(column)
        values = {r[column] for r in self.list_equipment(include_archived=True) if r[column]}
        if column == "site" and self.session is not None and not self.session.all_sites:
            values |= set(self.session.sites)
        return sorted(values)

    @staticmethod
    def _clean(data: dict) -> dict:
        """Оставляет только известные поля и подставляет значения по умолчанию."""
        defaults = {"p_min": 0.0, "p_max": 10.0, "t_min": 0.0, "t_max": 100.0,
                    "status": "Желіде", "prob": 1, "impact": 1}
        clean = {}
        for field in EQUIPMENT_FIELDS:
            value = data.get(field, defaults.get(field, ""))
            clean[field] = value.strip() if isinstance(value, str) else value
        for field in ("code", "name", "type", "site"):
            if not clean[field]:
                raise ValueError(f"«{FIELD_LABELS[field]}» өрісі міндетті")
        if clean["p_min"] >= clean["p_max"] or clean["t_min"] >= clean["t_max"]:
            raise ValueError("Аралықтың төменгі шегі жоғарғы шегінен кіші болуы керек")
        clean["risk_level"] = risk_level(risk_score(int(clean["prob"]), int(clean["impact"])))
        return clean

    def add_equipment(self, data: dict, log=True) -> int:
        self.require("equipment.create", data.get("code", ""))
        clean = self._clean(data)
        self._require_site(clean["site"])
        if self.code_exists(clean["code"]):
            raise ValueError(f"«{clean['code']}» коды бұрыннан тіркелген")
        clean["created_at"] = clean["updated_at"] = now_ts()
        columns = ", ".join(clean)
        marks = ", ".join("?" for _ in clean)
        cur = self.conn.execute(
            f"INSERT INTO equipment ({columns}) VALUES ({marks})", list(clean.values()))
        self.conn.commit()
        if log:
            self.add_log(cur.lastrowid, clean["code"], "Қосылды", clean["name"],
                         after=f"{clean['code']} · {clean['site']}")
        return cur.lastrowid

    def editable_fields(self):
        """Какие поля паспорта пользователь может менять (для формы и проверки)."""
        if self.can("equipment.edit"):
            fields = set(EQUIPMENT_FIELDS)
        else:
            fields = {"status", "note"} if self.can("equipment.state") else set()
        if self.can("risk.edit"):
            return fields | {"prob", "impact"}
        return fields - {"prob", "impact"}

    def update_equipment(self, eid: int, data: dict):
        self._require_scope(eid)
        old = self._raw_equipment(eid)
        clean = self._clean({**dict(old), **data})
        changed = [f for f in EQUIPMENT_FIELDS if str(old[f]) != str(clean[f])]
        allowed = self.editable_fields()
        denied = [f for f in changed if f not in allowed]
        if denied:
            perm = "risk.edit" if set(denied) <= {"prob", "impact"} else "equipment.edit"
            self.require(perm, old["code"])
        if "site" in changed:
            self._require_site(clean["site"])
        if self.code_exists(clean["code"], exclude_id=eid):
            raise ValueError(f"«{clean['code']}» коды бұрыннан тіркелген")
        # В журнал записываем значения «до → после»
        changes = [f"{FIELD_LABELS[f]}: {old[f]} → {clean[f]}" for f in changed]
        clean["updated_at"] = now_ts()
        assignments = ", ".join(f"{k} = ?" for k in clean)
        self.conn.execute(
            f"UPDATE equipment SET {assignments} WHERE id = ?", [*clean.values(), eid])
        self.conn.commit()
        if changes:
            self.add_log(eid, clean["code"], "Өңделді", "; ".join(changes),
                         before="; ".join(f"{f}={old[f]}" for f in changed),
                         after="; ".join(f"{f}={clean[f]}" for f in changed))

    def set_risk(self, eid: int, prob: int, impact: int, source="Қолмен"):
        """Сохраняет новую оценку риска R = P × I."""
        self.require("risk.edit")
        self._require_scope(eid)
        old = self._raw_equipment(eid)
        level = risk_level(risk_score(prob, impact))
        self.conn.execute(
            "UPDATE equipment SET prob = ?, impact = ?, risk_level = ?, updated_at = ? WHERE id = ?",
            (prob, impact, level, now_ts(), eid))
        self.conn.commit()
        self.add_log(eid, old["code"], "Тәуекел бағаланды",
                     f"{source}: P {old['prob']}→{prob}, I {old['impact']}→{impact}, "
                     f"R = {prob * impact} ({level})",
                     before=f"P={old['prob']}; I={old['impact']}", after=f"P={prob}; I={impact}")

    def archive_equipment(self, eid: int, archived=True):
        """Архивация: запись не удаляется, история сохраняется."""
        self.require("equipment.archive")
        self._require_scope(eid)
        eq = self._raw_equipment(eid)
        self.conn.execute("UPDATE equipment SET archived = ?, updated_at = ? WHERE id = ?",
                          (1 if archived else 0, now_ts(), eid))
        self.conn.commit()
        self.add_log(eid, eq["code"], "Архивтелді" if archived else "Архивтен қайтарылды")

    def delete_equipment(self, eid: int):
        """Полное удаление записи вместе с телеметрией и задачами."""
        self.require("equipment.delete")
        self._require_scope(eid)
        eq = self._raw_equipment(eid)
        self.conn.execute("DELETE FROM equipment WHERE id = ?", (eid,))
        self.conn.commit()
        self.add_log(None, eq["code"], "Жойылды", eq["name"],
                     before=f"{eq['code']} · {eq['name']} · {eq['site']}")

    # -------------------------------------------------------- телеметрия
    def save_ai_analysis(self, eid, result):
        """Save a successful AI analysis for permitted equipment."""
        self.require("diagnostics.run")
        self._require_scope(eid)

        if not result.get("ok"):
            raise ValueError("AI analysis was not successful")

        import json

        with self.conn:
            cursor = self.conn.execute(
                """
                INSERT INTO ai_analysis_history (
                    equipment_id, created_at, risk_level,
                    prob_score, probabilities, measurements,
                    out_count, anomaly_count, forecast,
                    explanation, recommendation, overdue
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    eid,
                    datetime.now().isoformat(timespec="seconds"),
                    result["level"],
                    result["prob_score"],
                    json.dumps(result["proba"]),
                    result["n"],
                    result["out_count"],
                    len(result["anomaly_idx"]),
                    json.dumps(result["forecast"], ensure_ascii=False),
                    json.dumps(result["explanation"], ensure_ascii=False),
                    result["recommendation"],
                    int(result["overdue"])
                )
            )

        logger.info(
            "AI analysis saved | equipment_id=%s | analysis_id=%s",
            eid, cursor.lastrowid
        )

        return cursor.lastrowid

    def get_ai_dashboard_stats(self):
        """Return scoped AI analytics for the dashboard."""
        empty = {
            "total": 0,
            "analyzed": 0,
            "average_score": 0.0,
            "recent": [],
            "trend": []
        }

        if not self.can("telemetry.read"):
            return empty

        ids = [e["id"] for e in self.list_equipment()]

        if not ids:
            return empty

        placeholders = ",".join("?" for _ in ids)

        rows = self.conn.execute(
            f"""
            SELECT h.*, e.code, e.name
            FROM ai_analysis_history h
            JOIN equipment e ON e.id = h.equipment_id
            WHERE h.equipment_id IN ({placeholders})
            ORDER BY h.id DESC
            """,
            ids
        ).fetchall()

        latest = {}
        daily = {}

        for row in rows:
            latest.setdefault(
                row["equipment_id"], row["prob_score"]
            )

            day = row["created_at"][:10]

            daily.setdefault(day, []).append(
                row["prob_score"]
            )

        trend = [
            {
                "date": day,
                "score": round(
                    sum(daily[day]) / len(daily[day]), 2
                )
            }
            for day in sorted(daily)[-14:]
        ]

        return {
            "total": len(rows),
            "analyzed": len(latest),
            "average_score": round(
                sum(latest.values()) / len(latest), 2
            ) if latest else 0.0,
            "recent": [dict(row) for row in rows[:6]],
            "trend": trend
        }

    def get_ai_history(self, eid, limit=50):
        """Return AI analysis history within the user's access scope."""
        self.require("telemetry.read")
        self._require_scope(eid)

        import json

        limit = max(1, min(int(limit), 500))

        rows = self.conn.execute(
            """
            SELECT *
            FROM ai_analysis_history
            WHERE equipment_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (eid, limit)
        ).fetchall()

        history = []

        for row in rows:
            item = dict(row)

            for field in ("probabilities", "forecast", "explanation"):
                item[field] = json.loads(item[field])

            history.append(item)

        return history

    def get_telemetry(self, eid: int, limit=48):
        if not self.can("telemetry.read") or not self.in_scope(eid):
            return []
        rows = self.conn.execute(
            "SELECT * FROM telemetry WHERE equipment_id = ? ORDER BY ts DESC, id DESC LIMIT ?",
            (eid, limit)).fetchall()
        return rows[::-1]            # в хронологическом порядке

    def add_telemetry(self, eid: int, pressure: float, temperature: float, ts=None):
        self.require("telemetry.add")
        self._require_scope(eid)
        self.conn.execute(
            "INSERT INTO telemetry (equipment_id, ts, pressure, temperature) VALUES (?, ?, ?, ?)",
            (eid, ts or now_ts(), float(pressure), float(temperature)))
        self.conn.commit()
        eq = self._raw_equipment(eid)
        self.add_log(eid, eq["code"], "Өлшем қосылды",
                     f"Қысым {pressure:g}, температура {temperature:g}")

    def replace_telemetry(self, eid: int, profile: str, channel="p", now=None, seed=None):
        """Заменяет телеметрию оборудования рядом по выбранному сценарию."""
        self.require("telemetry.replace")
        self._require_scope(eid)
        eq = self._raw_equipment(eid)
        now = now or datetime.now().replace(second=0, microsecond=0)
        series = generate_series(profile, eq["p_min"], eq["p_max"], eq["t_min"], eq["t_max"],
                                 seed if seed is not None else eq["code"], channel=channel)
        self.conn.execute("DELETE FROM telemetry WHERE equipment_id = ?", (eid,))
        n = len(series)
        self.conn.executemany(
            "INSERT INTO telemetry (equipment_id, ts, pressure, temperature) VALUES (?, ?, ?, ?)",
            [(eid, (now - timedelta(minutes=30 * (n - 1 - i))).strftime("%Y-%m-%d %H:%M"), p, t)
             for i, (p, t) in enumerate(series)])
        self.conn.commit()

    # ---------------------------------------------------------- аномалии
    def list_anomalies(self, limit=10, eid=None):
        if not self.can("equipment.read"):
            return []
        scope, params = self._scope_sql()
        sql = ("SELECT a.*, e.code, e.name, e.site FROM anomalies a "
               "JOIN equipment e ON e.id = a.equipment_id WHERE e.archived = 0" + scope)
        if eid:
            sql += " AND a.equipment_id = ?"
            params.append(eid)
        sql += " ORDER BY a.ts DESC, a.id DESC LIMIT ?"
        return self.conn.execute(sql, [*params, limit]).fetchall()

    def count_recent_anomalies(self, hours=24) -> int:
        since = (datetime.now() - timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M")
        scope, params = self._scope_sql()
        return self.conn.execute(
            "SELECT COUNT(*) FROM anomalies a JOIN equipment e ON e.id = a.equipment_id "
            "WHERE e.archived = 0 AND a.ts >= ?" + scope, [since, *params]).fetchone()[0]

    def add_anomaly(self, eid, sign, change, level, ts=None) -> bool:
        """Добавляет аномалию; повтор (то же оборудование, время и признак) не пишется."""
        self.require("diagnostics.run")
        self._require_scope(eid)
        ts = ts or now_ts()
        exists = self.conn.execute(
            "SELECT 1 FROM anomalies WHERE equipment_id = ? AND ts = ? AND sign = ?",
            (eid, ts, sign)).fetchone()
        if exists:
            return False
        self.conn.execute(
            "INSERT INTO anomalies (equipment_id, ts, sign, change, level) VALUES (?, ?, ?, ?, ?)",
            (eid, ts, sign, change, level))
        self.conn.commit()
        if self.session is not None:
            self.add_log(eid, self._raw_equipment(eid)["code"], "Ауытқу тіркелді",
                         f"{sign} ({change}), {level}")
        return True

    def acknowledge_anomaly(self, aid: int):
        """Оператор/инженер подтверждает получение предупреждения."""
        self.require("alerts.ack")
        row = self.conn.execute("SELECT * FROM anomalies WHERE id = ?", (aid,)).fetchone()
        if row is None:
            raise ValueError("Ескерту табылмады")
        self._require_scope(row["equipment_id"])
        if row["ack_at"]:
            return
        self.conn.execute("UPDATE anomalies SET ack_by = ?, ack_at = ? WHERE id = ?",
                          (self._actor()[1], now_ts(), aid))
        self.conn.commit()
        self.add_log(row["equipment_id"], self._raw_equipment(row["equipment_id"])["code"],
                     "Ескерту расталды", row["sign"])

    # ------------------------------------------------------------ задачи
    def list_tasks(self, status="", date_from="", date_to="", eid=None):
        if not self.can("tasks.read"):
            return []
        scope, params = self._scope_sql()
        sql = ("SELECT t.*, e.code, e.name AS equipment_name FROM tasks t "
               "JOIN equipment e ON e.id = t.equipment_id WHERE 1=1" + scope)
        if status:
            sql += " AND t.status = ?"
            params.append(status)
        if date_from:
            sql += " AND t.due_date >= ?"
            params.append(date_from)
        if date_to:
            sql += " AND t.due_date <= ?"
            params.append(date_to)
        if eid:
            sql += " AND t.equipment_id = ?"
            params.append(eid)
        return self.conn.execute(sql + " ORDER BY t.due_date, t.due_time, t.id", params).fetchall()

    def get_task(self, tid):
        task = self.conn.execute("SELECT * FROM tasks WHERE id = ?", (tid,)).fetchone()
        if task is None or not self.can("tasks.read") or not self.in_scope(task["equipment_id"]):
            return None
        return task

    def _task_or_denied(self, tid):
        task = self.conn.execute("SELECT * FROM tasks WHERE id = ?", (tid,)).fetchone()
        if task is None:
            raise ValueError("Тапсырма табылмады")
        self._require_scope(task["equipment_id"])
        return task

    @staticmethod
    def _clean_task(data: dict) -> dict:
        for field in ("work_type", "assignee", "due_date"):
            if not str(data.get(field, "")).strip():
                raise ValueError("Жұмыс түрі, орындаушы және күні міндетті")
        if data.get("status", TASK_STATUSES[0]) not in TASK_STATUSES:
            raise ValueError("Белгісіз тапсырма күйі")
        return {
            "equipment_id": int(data["equipment_id"]),
            "work_type": data["work_type"].strip(),
            "assignee": data["assignee"].strip(),
            "due_date": data["due_date"],
            "due_time": data.get("due_time", "09:00"),
            "priority": data.get("priority", "Орташа"),
            "status": data.get("status", TASK_STATUSES[0]),
            "note": data.get("note", "").strip(),
            "completed_at": data.get("completed_at", ""),
        }

    def add_task(self, data: dict, log=True) -> int:
        """Задача ТО (tasks.create) или заявка Оператора инженеру (tasks.request)."""
        kind = data.get("kind", "maintenance")
        if kind == "request" or not self.can("tasks.create"):
            self.require("tasks.request")
            kind = "request"
        self._require_scope(int(data["equipment_id"]))
        clean = self._clean_task(data)
        if kind == "request":
            clean["status"], clean["completed_at"] = TASK_STATUSES[0], ""
        clean["kind"] = kind
        clean["created_by"] = self.session.user_id if self.session else None
        clean["created_at"] = now_ts()
        columns = ", ".join(clean)
        marks = ", ".join("?" for _ in clean)
        cur = self.conn.execute(
            f"INSERT INTO tasks ({columns}) VALUES ({marks})", list(clean.values()))
        self.conn.commit()
        if log:
            eq = self._raw_equipment(clean["equipment_id"])
            self.add_log(eq["id"], eq["code"],
                         "Өтінім жіберілді" if kind == "request" else "Тапсырма құрылды",
                         f"{clean['work_type']} · {clean['assignee']} · {clean['due_date']}",
                         entity="task", entity_id=cur.lastrowid)
        return cur.lastrowid

    def update_task(self, tid: int, data: dict):
        self.require("tasks.edit")
        old = self._task_or_denied(tid)
        clean = self._clean_task(data)
        self._require_scope(clean["equipment_id"])
        assignments = ", ".join(f"{k} = ?" for k in clean)
        self.conn.execute(f"UPDATE tasks SET {assignments} WHERE id = ?", [*clean.values(), tid])
        self.conn.commit()
        changed = [k for k in clean if k != "status" and str(old[k]) != str(clean[k])]
        if changed:
            eq = self._raw_equipment(clean["equipment_id"])
            self.add_log(eq["id"], eq["code"], "Тапсырма өңделді",
                         "; ".join(f"{k}: {old[k]} → {clean[k]}" for k in changed),
                         entity="task", entity_id=tid,
                         before="; ".join(f"{k}={old[k]}" for k in changed),
                         after="; ".join(f"{k}={clean[k]}" for k in changed))

    def set_task_status(self, tid: int, status: str):
        """Жоспарланған → Орындалуда → Аяқталды.

        При завершении работы обновляется дата последнего ТО оборудования.
        """
        self.require("tasks.complete")
        if status not in TASK_STATUSES:
            raise ValueError("Белгісіз тапсырма күйі")
        task = self._task_or_denied(tid)
        today = date.today().isoformat()
        done = status == "Аяқталды"
        self.conn.execute("UPDATE tasks SET status = ?, completed_at = ? WHERE id = ?",
                          (status, today if done else "", tid))
        if done:
            self.conn.execute(
                "UPDATE equipment SET last_service = ?, updated_at = ? WHERE id = ?",
                (today, now_ts(), task["equipment_id"]))
        self.conn.commit()
        eq = self._raw_equipment(task["equipment_id"])
        self.add_log(eq["id"], eq["code"], "Тапсырма күйі өзгерді",
                     f"{task['work_type']}: {task['status']} → {status}",
                     entity="task", entity_id=tid, before=task["status"], after=status)

    def delete_task(self, tid: int):
        self.require("tasks.delete")
        task = self._task_or_denied(tid)
        self.conn.execute("DELETE FROM tasks WHERE id = ?", (tid,))
        self.conn.commit()
        eq = self._raw_equipment(task["equipment_id"])
        self.add_log(eq["id"], eq["code"], "Тапсырма жойылды",
                     f"{task['work_type']} · {task['due_date']}", entity="task", entity_id=tid,
                     before=f"{task['work_type']} · {task['assignee']} · {task['status']}")

    # ------------------------------------------------------------ журнал
    def _actor(self):
        s = self.session
        return (s.user_id, f"{s.full_name} ({s.username})") if s else (None, SYSTEM_USER)

    def add_log(self, eid, code, action, details="", entity="equipment", entity_id=None,
                before="", after=""):
        """Запись в журнал. Автор всегда берётся из текущей сессии. Пароли сюда не попадают."""
        uid, name = self._actor()
        self.conn.execute(
            "INSERT INTO audit_log (equipment_id, code, ts, user, action, details, user_id, "
            "entity, entity_id, before_value, after_value) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (eid, code, now_ts(), name, action, details, uid, entity,
             entity_id if entity_id is not None else eid, before, after))
        self.conn.commit()

    def list_log(self, eid, limit=20):
        self.require("audit.read")
        self._require_scope(eid)
        return self.conn.execute(
            "SELECT * FROM audit_log WHERE equipment_id = ? ORDER BY id DESC LIMIT ?",
            (eid, limit)).fetchall()

    def list_audit(self, search="", action="", limit=1000):
        """Общий журнал действий в области доступа (старые записи без учётной записи тоже)."""
        self.require("audit.read")
        rows = self.conn.execute(
            "SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit * 3,)).fetchall()
        s = self.session
        if s is not None and not s.all_sites:
            ids = self.scoped_ids()
            users = {u["id"] for u in self._users_overlapping()} | {s.user_id}
            rows = [r for r in rows if (r["equipment_id"] in ids) or (
                r["entity"] in ("user", "auth") and (r["user_id"] in users or (
                    r["entity"] == "user" and r["entity_id"] in users)))]
        needle = search.strip().casefold()
        if needle:
            rows = [r for r in rows if any(needle in str(r[c] or "").casefold()
                                           for c in ("code", "user", "action", "details"))]
        if action:
            rows = [r for r in rows if r["action"] == action]
        return rows[:limit]

    def log_export(self, what, count):
        self.add_log(None, what, "Экспорт", f"{count} жол", entity="report")

    # ===================================================== пользователи
    def has_active_users(self) -> bool:
        return self.conn.execute(
            "SELECT 1 FROM users WHERE is_active = 1 LIMIT 1").fetchone() is not None

    def get_setting(self, key) -> int:
        row = self.conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return int(row["value"] if row else {**DEFAULT_SETTINGS, **FLAG_SETTINGS}[key])

    def set_settings(self, values: dict):
        self.require("settings.manage", "settings")
        for key, value in values.items():
            if key not in DEFAULT_SETTINGS or not 1 <= int(value) <= 1440:
                raise ValueError("Мән 1 мен 1440 аралығында болуы керек")
            old = self.get_setting(key)
            if old != int(value):
                self.conn.execute("UPDATE settings SET value = ? WHERE key = ?", (str(int(value)), key))
                self.add_log(None, key, "Баптаулар өзгертілді",
                             f"{SETTING_LABELS[key]}: {old} → {int(value)}", entity="system",
                             before=str(old), after=str(int(value)))
        self.conn.commit()

    def validate_backup(self, path):
        """Validate SQLite integrity and application schema."""
        self.require("settings.manage", "backup.validate")

        from pathlib import Path

        source = Path(path).expanduser().resolve()

        if not source.is_file():
            raise ValueError("Резервтік көшірме табылмады.")

        required_tables = {
            "equipment",
            "telemetry",
            "anomalies",
            "tasks",
            "users",
            "settings",
            "audit_log",
            "user_sites",
            "user_equipment",
            "email_codes",
            "password_resets"
        }

        connection = None

        try:
            connection = sqlite3.connect(
                source.as_uri() + "?mode=ro",
                uri=True
            )

            integrity = connection.execute(
                "PRAGMA integrity_check"
            ).fetchall()

            if integrity != [("ok",)]:
                raise ValueError(
                    "Деректер қорының тұтастығы бұзылған."
                )

            tables = {
                row[0] for row in connection.execute(
                    "SELECT name FROM sqlite_master "
                    "WHERE type = 'table'"
                )
            }

            missing = required_tables - tables

            if missing:
                raise ValueError(
                    "Қажетті кестелер жоқ: "
                    + ", ".join(sorted(missing))
                )

            violations = connection.execute(
                "PRAGMA foreign_key_check"
            ).fetchall()

            if violations:
                raise ValueError(
                    "Деректер байланысының тұтастығы бұзылған."
                )

            counts = {}

            for table in (
                "equipment",
                "users",
                "telemetry",
                "tasks",
                "ai_analysis_history"
            ):
                counts[table] = (
                    connection.execute(
                        f"SELECT COUNT(*) FROM {table}"
                    ).fetchone()[0]
                    if table in tables else 0
                )

            return {
                "valid": True,
                "path": str(source),
                "size_bytes": source.stat().st_size,
                "modified_at": datetime.fromtimestamp(
                    source.stat().st_mtime
                ).isoformat(timespec="seconds"),
                "tables": len(tables),
                "records": counts
            }

        except sqlite3.Error as error:
            raise ValueError(
                f"SQLite көшірмесін оқу мүмкін емес: {error}"
            ) from error

        finally:
            if connection is not None:
                connection.close()

    def backup(self, path):
        """Create a private, non-overwriting SQLite backup."""
        self.require("settings.manage", "backup")

        import os
        from pathlib import Path

        destination = Path(path).expanduser().resolve()

        if self.path != ":memory:":
            current = Path(self.path).expanduser().resolve()

            if destination == current:
                raise ValueError(
                    "Ағымдағы деректер қорын алмастыруға болмайды."
                )

        try:
            fd = os.open(
                destination,
                os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                0o600
            )
            os.close(fd)
        except FileExistsError as error:
            raise ValueError(
                "Бұл файл бар. Басқа атауды таңдаңыз."
            ) from error

        try:
            target = sqlite3.connect(str(destination))

            try:
                self.conn.backup(target)
            finally:
                target.close()

            self.validate_backup(str(destination))

        except Exception:
            destination.unlink(missing_ok=True)
            raise

        self.add_log(
            None,
            "backup",
            "Резервтік көшірме жасалды",
            str(destination),
            entity="system"
        )

        logger.info("Database backup created")

    def restore_backup(self, path):
        """Restore a validated backup and invalidate the session."""
        self.require("settings.manage", "backup.restore")

        from pathlib import Path
        from uuid import uuid4

        if self.path == ":memory:":
            raise ValueError(
                "Уақытша деректер қорын қалпына келтіру мүмкін емес."
            )

        source = Path(path).expanduser().resolve()
        current = Path(self.path).expanduser().resolve()

        if source == current or (
            source.exists() and current.exists()
            and source.samefile(current)
        ):
            raise ValueError(
                "Ағымдағы деректер қорын таңдауға болмайды."
            )

        self.validate_backup(str(source))

        folder = current.parent / "backups"
        folder.mkdir(mode=0o700, exist_ok=True)

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")

        safety = folder / (
            f"before_restore_{stamp}_{uuid4().hex[:8]}.db"
        )

        self.conn.commit()
        self.backup(str(safety))
        safety.chmod(0o600)
        self.validate_backup(str(safety))

        try:
            incoming = sqlite3.connect(
                source.as_uri() + "?mode=ro",
                uri=True
            )

            try:
                incoming.backup(self.conn)
            finally:
                incoming.close()

            self.conn.executescript(SCHEMA)
            self._migrate()

            integrity = self.conn.execute(
                "PRAGMA integrity_check"
            ).fetchone()[0]

            if integrity != "ok":
                raise ValueError(
                    "Қалпына келтірілген база зақымдалған."
                )

            if self.conn.execute(
                "PRAGMA foreign_key_check"
            ).fetchone():
                raise ValueError(
                    "Деректер байланысы бұзылған."
                )

            self.conn.commit()

        except Exception as error:
            self.conn.rollback()

            rollback = sqlite3.connect(
                safety.as_uri() + "?mode=ro",
                uri=True
            )

            try:
                rollback.backup(self.conn)
            finally:
                rollback.close()

            raise ValueError(
                f"Қалпына келтіру қатесі: {error}"
            ) from error

        logger.info("Database recovery completed")

        self.session = None
        self.pending_login = None

        self.add_log(
            None,
            "restore",
            "Деректер қоры қалпына келтірілді",
            str(source),
            entity="system"
        )

        return {
            "restored": True,
            "source": str(source),
            "safety_backup": str(safety)
        }

    def _user_row(self, uid):
        return self.conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()

    def user_scope(self, uid):
        sites = {r["site"] for r in self.conn.execute(
            "SELECT site FROM user_sites WHERE user_id = ?", (uid,))}
        eqs = {r["equipment_id"] for r in self.conn.execute(
            "SELECT equipment_id FROM user_equipment WHERE user_id = ?", (uid,))}
        return sites, eqs

    def _make_session(self, row) -> Session:
        sites, eqs = self.user_scope(row["id"])
        return Session(row["id"], row["username"], row["full_name"], row["role"],
                       frozenset(sites), frozenset(eqs))

    def create_first_superadmin(self, username, full_name, password, email="") -> int:
        """Мастер первого запуска: только если в базе нет активных пользователей."""
        if self.has_active_users():
            raise PermissionDenied("Бірінші Суперадмин бұрыннан құрылған.")
        self._check_username(username)
        if not full_name.strip():
            raise ValueError("Аты-жөнін енгізіңіз.")
        problem = password_problem(password)
        if problem:
            raise ValueError(problem)
        email = self._check_email(email)
        now = now_ts()
        cur = self.conn.execute(
            "INSERT INTO users (username, full_name, role, password_hash, must_change_password, "
            "email, created_at, updated_at) VALUES (?, ?, ?, ?, 0, ?, ?, ?)",
            (username.strip(), full_name.strip(), SUPERADMIN, hash_password(password), email,
             now, now))
        self.conn.commit()
        self.add_log(None, username.strip(), "Бірінші Суперадмин құрылды", full_name.strip(),
                     entity="user", entity_id=cur.lastrowid)
        return cur.lastrowid

    def register_user(self, username, full_name, password, email="", code="") -> int:
        """Самостоятельная регистрация: роль «Пайдаланушы», учётка ждёт одобрения."""
        if not self.has_active_users():
            raise PermissionDenied("Алдымен бірінші Суперадмин тіркелгісін құрыңыз.")
        self._check_username(username)
        if not full_name.strip():
            raise ValueError("Аты-жөнін енгізіңіз.")
        problem = password_problem(password)
        if problem:
            raise ValueError(problem)
        email = self._check_email(email, required=True)
        if mailer.is_configured(self.mail_config()):
            self._check_code("register", code, email=email)   # почта подтверждена кодом
        now = now_ts()
        cur = self.conn.execute(
            "INSERT INTO users (username, full_name, role, password_hash, must_change_password, "
            "is_active, pending, email, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, 0, 0, 1, ?, ?, ?)",
            (username.strip(), full_name.strip(), SELF_REGISTER_ROLE, hash_password(password),
             email, now, now))
        self.conn.commit()
        self.add_log(None, username.strip(), "Тіркелу өтінімі", full_name.strip(),
                     entity="user", entity_id=cur.lastrowid)
        return cur.lastrowid

    def authenticate(self, username: str, password: str):
        """Вход. Возвращает (Session, нужно_сменить_пароль) или бросает AuthError."""
        username = username.strip()
        row = self.conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        generic = "Логин немесе құпиясөз қате."
        if row is None:
            self.add_log(None, username[:64] or "—", "Кіру сәтсіз", "Белгісіз логин", entity="auth")
            raise AuthError(generic)
        if not row["is_active"]:
            pending = bool(row["pending"])
            self.add_log(None, row["username"], "Кіру сәтсіз",
                         "Тіркелу расталмаған" if pending else "Тіркелгі өшірілген",
                         entity="auth", entity_id=row["id"])
            if pending and verify_password(password, row["password_hash"]):
                raise AuthError("Тіркелгі әкімшінің растауын күтуде.")
            raise AuthError(generic if pending else "Тіркелгі өшірілген. Әкімшіге хабарласыңыз.")
        now = datetime.now()
        if row["locked_until"] and row["locked_until"] > ts_seconds(now):
            left = datetime.strptime(row["locked_until"], "%Y-%m-%d %H:%M:%S") - now
            minutes = max(1, int(left.total_seconds() // 60) + 1)
            self.add_log(None, row["username"], "Кіру сәтсіз", "Тіркелгі бұғатталған",
                         entity="auth", entity_id=row["id"])
            raise AuthError(f"Тіркелгі уақытша бұғатталған. {minutes} минуттан кейін қайталаңыз.")
        if not verify_password(password, row["password_hash"]):
            failed = row["failed_attempts"] + 1
            limit = self.get_setting("max_failed_attempts")
            if failed >= limit:
                until = ts_seconds(now + timedelta(minutes=self.get_setting("lock_minutes")))
                self.conn.execute("UPDATE users SET failed_attempts = 0, locked_until = ? "
                                  "WHERE id = ?", (until, row["id"]))
                self.conn.commit()
                self.add_log(None, row["username"], "Тіркелгі бұғатталды",
                             f"{failed} қате әрекет, {until} дейін", entity="auth",
                             entity_id=row["id"])
                raise AuthError("Қате әрекеттер тым көп. Тіркелгі уақытша бұғатталды.")
            self.conn.execute("UPDATE users SET failed_attempts = ? WHERE id = ?",
                              (failed, row["id"]))
            self.conn.commit()
            self.add_log(None, row["username"], "Кіру сәтсіз",
                         f"Қате құпиясөз ({failed}/{limit})", entity="auth", entity_id=row["id"])
            raise AuthError(generic)
        self.conn.execute("UPDATE users SET failed_attempts = 0, locked_until = '' WHERE id = ?",
                          (row["id"],))
        self.conn.commit()
        if self.login_code_required(row):
            # Пароль верный — второй шаг: код на почту (двухфакторный вход)
            self._issue_code("login", row["email"], row["id"])
            self.pending_login = row["id"]
            self.add_log(None, row["username"], "Кіру коды жіберілді", mask_email(row["email"]),
                         entity="auth", entity_id=row["id"])
            return None, bool(row["must_change_password"])
        return self._finish_login(row)

    def login_code_required(self, row) -> bool:
        return (self.get_setting("login_2fa") == 1 and bool(row["email"])
                and mailer.is_configured(self.mail_config()))

    def complete_login(self, code):
        """Второй шаг входа: проверка кода из письма."""
        if self.pending_login is None:
            raise AuthError("Алдымен логин мен құпиясөзді енгізіңіз.")
        row = self._user_row(self.pending_login)
        try:
            self._check_code("login", code, user_id=row["id"])
        except ValueError as error:
            self.add_log(None, row["username"], "Кіру сәтсіз", "Қате немесе ескі код",
                         entity="auth", entity_id=row["id"])
            raise AuthError(str(error)) from error
        self.pending_login = None
        return self._finish_login(row)

    def resend_login_code(self):
        if self.pending_login is None:
            raise AuthError("Алдымен логин мен құпиясөзді енгізіңіз.")
        row = self._user_row(self.pending_login)
        self._issue_code("login", row["email"], row["id"])

    def _finish_login(self, row):
        self.conn.execute("UPDATE users SET last_login = ? WHERE id = ?", (now_ts(), row["id"]))
        self.conn.commit()
        self.session = self._make_session(row)
        self.add_log(None, row["username"], "Жүйеге кірді", ROLE_TITLES[row["role"]],
                     entity="auth", entity_id=row["id"])
        return self.session, bool(row["must_change_password"])

    def logout(self):
        if self.session is not None:
            self.add_log(None, self.session.username, "Жүйеден шықты", entity="auth",
                         entity_id=self.session.user_id)
        self.session = None

    def change_password(self, old_password, new_password):
        s = self.session
        if s is None:
            raise PermissionDenied("Алдымен жүйеге кіріңіз.")
        row = self._user_row(s.user_id)
        if not verify_password(old_password, row["password_hash"]):
            self.add_log(None, s.username, "Құпиясөзді өзгерту сәтсіз", "Ағымдағы құпиясөз қате",
                         entity="user", entity_id=s.user_id)
            raise ValueError("Ағымдағы құпиясөз қате.")
        problem = password_problem(new_password)
        if problem:
            raise ValueError(problem)
        if new_password == old_password:
            raise ValueError("Жаңа құпиясөз ескісінен өзгеше болуы керек.")
        self.conn.execute("UPDATE users SET password_hash = ?, must_change_password = 0, "
                          "updated_at = ? WHERE id = ?",
                          (hash_password(new_password), now_ts(), s.user_id))
        self.conn.commit()
        self.add_log(None, s.username, "Құпиясөз өзгертілді", entity="user", entity_id=s.user_id)

    # ------------------------------------------- область и права над учётками
    def all_sites(self):
        """Площадки, доступные текущему пользователю для назначения."""
        s = self.session
        if s is None or s.all_sites:
            rows = self.conn.execute("SELECT site FROM equipment UNION SELECT site FROM user_sites")
            return sorted({r[0] for r in rows if r[0]})
        return sorted(set(s.sites))

    def _users_overlapping(self):
        """Учётки, область которых пересекается с областью текущего пользователя."""
        mine = self.scoped_ids()
        my_sites = set(self.session.sites) if self.session else set()
        result = []
        for u in self.conn.execute("SELECT * FROM users"):
            sites, eqs = self.user_scope(u["id"])
            if sites & my_sites or eqs & mine:
                result.append(u)
        return result

    def can_manage_user(self, target) -> bool:
        s = self.session
        if target is None or not self.can("users.manage"):
            return False
        if s is None or s.role == SUPERADMIN:
            return True
        if target["id"] == s.user_id or target["role"] not in ADMIN_ASSIGNABLE:
            return False
        if target["pending"]:                 # новая регистрация — её может одобрить Админ
            return True
        return self._within_my_scope(*self.user_scope(target["id"])) and (
            self._has_scope(target["id"]) or target["created_by"] == s.user_id)

    def _has_scope(self, uid):
        sites, eqs = self.user_scope(uid)
        return bool(sites or eqs)

    def _within_my_scope(self, sites, eqs) -> bool:
        s = self.session
        if s is None or s.all_sites:
            return True
        return set(sites) <= set(s.sites) and set(eqs) <= self.scoped_ids()

    def list_users(self, search="", role="", site="", status=""):
        """Учётки, видимые текущему пользователю (Админ — только своей области)."""
        self.require("users.read")
        s = self.session
        result = []
        for u in self.conn.execute("SELECT * FROM users ORDER BY id").fetchall():
            if s is not None and s.role != SUPERADMIN:
                if u["id"] != s.user_id and not self.can_manage_user(u):
                    continue
            sites, eqs = self.user_scope(u["id"])
            if role and u["role"] != role:
                continue
            if site and site not in sites and u["role"] != SUPERADMIN:
                continue
            if status and self.user_status(u) != status:
                continue
            needle = search.strip().casefold()
            if needle and needle not in u["username"].casefold() and \
                    needle not in u["full_name"].casefold():
                continue
            result.append(u)
        return result

    @staticmethod
    def user_status(u) -> str:
        if u["pending"]:
            return "Растауды күтуде"
        if not u["is_active"]:
            return "Өшірілген"
        if u["locked_until"] and u["locked_until"] > ts_seconds():
            return "Бұғатталған"
        return "Белсенді"

    def user_stats(self):
        users = self.list_users()
        active = [u for u in users if u["is_active"]]
        by_role = {r: sum(1 for u in active if u["role"] == r) for r in ROLES}
        sites = self.all_sites()
        covered = set()
        for u in active:
            if u["role"] == SUPERADMIN:
                continue
            us, ue = self.user_scope(u["id"])
            covered |= us
            for eid in ue:
                eq = self._raw_equipment(eid)
                if eq:
                    covered.add(eq["site"])
        return {"total": len(users), "active": len(active),
                "locked": sum(1 for u in users if self.user_status(u) == "Бұғатталған"),
                "pending": sum(1 for u in users if u["pending"]),
                "inactive": sum(1 for u in users if not u["is_active"] and not u["pending"]),
                "by_role": by_role,
                "sites_total": len(sites), "sites_covered": len(covered & set(sites))}

    def _check_username(self, username):
        if not USERNAME_RE.match(username.strip()):
            raise ValueError("Логин: 3–32 латын әрпі, сан, «.», «_» немесе «-».")
        if self.conn.execute("SELECT 1 FROM users WHERE username = ?",
                             (username.strip(),)).fetchone():
            raise ValueError(f"«{username.strip()}» логині бос емес.")

    def _validate_scope(self, role, sites, eqs):
        sites = {x.strip() for x in sites if x.strip()}
        eqs = {int(x) for x in eqs} if role in EQUIPMENT_SCOPE_ROLES else set()
        if role == SUPERADMIN:
            return set(), set()
        if not self._within_my_scope(sites, eqs):
            raise PermissionDenied("Өз аймағыңыздан тыс нысан немесе жабдық тағайындауға болмайды.")
        return sites, eqs

    def _save_scope(self, uid, sites, eqs):
        self.conn.execute("DELETE FROM user_sites WHERE user_id = ?", (uid,))
        self.conn.execute("DELETE FROM user_equipment WHERE user_id = ?", (uid,))
        self.conn.executemany("INSERT INTO user_sites VALUES (?, ?)", [(uid, x) for x in sites])
        self.conn.executemany("INSERT INTO user_equipment VALUES (?, ?)", [(uid, x) for x in eqs])

    def _require_role(self, role):
        allowed = self.session.assignable_roles() if self.session else [ADMIN, *ADMIN_ASSIGNABLE]
        if role not in allowed:
            if role == SUPERADMIN:
                raise PermissionDenied("Суперадмин рөлі тек жеке қорғалған әрекетпен беріледі.")
            self.require("users.assign_admin" if role == ADMIN else "users.grant_superadmin")
            raise PermissionDenied("Бұл рөлді тағайындауға рұқсатыңыз жоқ.")

    def create_user(self, username, full_name, role, sites=(), equipment_ids=(), email=""):
        """Новая учётка с временным паролем. Возвращает (id, временный пароль)."""
        self.require("users.manage", username)
        self._check_username(username)
        if not full_name.strip():
            raise ValueError("Аты-жөнін енгізіңіз.")
        self._require_role(role)
        sites, eqs = self._validate_scope(role, sites, equipment_ids)
        email = self._check_email(email)
        temp = generate_temp_password()
        now = now_ts()
        cur = self.conn.execute(
            "INSERT INTO users (username, full_name, role, password_hash, must_change_password, "
            "email, created_by, created_at, updated_at) VALUES (?, ?, ?, ?, 1, ?, ?, ?, ?)",
            (username.strip(), full_name.strip(), role, hash_password(temp), email,
             self.session.user_id if self.session else None, now, now))
        self._save_scope(cur.lastrowid, sites, eqs)
        self.conn.commit()
        self.add_log(None, username.strip(), "Пайдаланушы құрылды",
                     f"{full_name.strip()} · {ROLE_TITLES[role]} · {self._scope_text(sites, eqs)}",
                     entity="user", entity_id=cur.lastrowid,
                     after=f"role={role}; sites={sorted(sites)}; equipment={sorted(eqs)}")
        return cur.lastrowid, temp

    def _scope_text(self, sites, eqs):
        codes = []
        for eid in sorted(eqs):
            eq = self._raw_equipment(eid)
            if eq:
                codes.append(eq["code"])
        parts = [", ".join(sorted(sites))] if sites else []
        if codes:
            parts.append("жабдық: " + ", ".join(codes))
        return "; ".join(parts) or "аймақ жоқ"

    def _guard_manage(self, uid):
        target = self._user_row(uid)
        if target is None:
            raise ValueError("Пайдаланушы табылмады")
        if self.session is not None and uid == self.session.user_id:
            raise PermissionDenied("Өз рөліңізді, аймағыңызды немесе күйіңізді өзгертуге болмайды.")
        if not self.can_manage_user(target):
            self.require("users.manage", target["username"])
            self.add_log(None, target["username"], "Рұқсат жоқ",
                         "Аймақтан тыс немесе жоғары деңгейлі тіркелгі", entity="auth")
            raise PermissionDenied("Бұл тіркелгіні басқаруға рұқсатыңыз жоқ.")
        return target

    def _active_superadmins(self, exclude=None):
        return self.conn.execute(
            "SELECT COUNT(*) FROM users WHERE role = ? AND is_active = 1 AND id <> ?",
            (SUPERADMIN, exclude or -1)).fetchone()[0]

    def update_user(self, uid, full_name, role, sites=(), equipment_ids=(), email=None):
        self.require("users.manage")
        target = self._guard_manage(uid)
        if not full_name.strip():
            raise ValueError("Аты-жөнін енгізіңіз.")
        if email is not None and email.strip() != (target["email"] or ""):
            email = self._check_email(email, exclude_uid=uid)
            self.conn.execute("UPDATE users SET email = ? WHERE id = ?", (email, uid))
            self.add_log(None, target["username"], "Пошта өзгертілді",
                         f"{target['email'] or '—'} → {email or '—'}", entity="user",
                         entity_id=uid, before=target["email"] or "", after=email)
        if role != target["role"]:
            if target["role"] == SUPERADMIN and self._active_superadmins(exclude=uid) == 0:
                raise PermissionDenied("Соңғы белсенді Суперадминнің рөлін төмендетуге болмайды.")
            self._require_role(role)
        old_sites, old_eqs = self.user_scope(uid)
        sites, eqs = self._validate_scope(role, sites, equipment_ids)
        self.conn.execute("UPDATE users SET full_name = ?, role = ?, updated_at = ? WHERE id = ?",
                          (full_name.strip(), role, now_ts(), uid))
        self._save_scope(uid, sites, eqs)
        self.conn.commit()
        name = target["username"]
        if full_name.strip() != target["full_name"]:
            self.add_log(None, name, "Пайдаланушы өзгертілді",
                         f"Аты-жөні: {target['full_name']} → {full_name.strip()}", entity="user",
                         entity_id=uid, before=target["full_name"], after=full_name.strip())
        if role != target["role"]:
            self.add_log(None, name, "Рөл тағайындалды",
                         f"{ROLE_TITLES[target['role']]} → {ROLE_TITLES[role]}", entity="user",
                         entity_id=uid, before=target["role"], after=role)
        if (sites, eqs) != (old_sites, old_eqs):
            self.add_log(None, name, "Аймақ өзгертілді",
                         f"{self._scope_text(old_sites, old_eqs)} → {self._scope_text(sites, eqs)}",
                         entity="user", entity_id=uid,
                         before=f"sites={sorted(old_sites)}; equipment={sorted(old_eqs)}",
                         after=f"sites={sorted(sites)}; equipment={sorted(eqs)}")

    def set_user_active(self, uid, active: bool):
        self.require("users.manage")
        target = self._guard_manage(uid)
        if not active and target["role"] == SUPERADMIN and self._active_superadmins(uid) == 0:
            raise PermissionDenied("Соңғы белсенді Суперадминді өшіруге болмайды.")
        self.conn.execute("UPDATE users SET is_active = ?, pending = 0, updated_at = ? "
                          "WHERE id = ?", (1 if active else 0, now_ts(), uid))
        self.conn.commit()
        action = "Тіркелгі белсендірілді" if active else "Тіркелгі өшірілді"
        if target["pending"]:
            action = "Тіркелу расталды" if active else "Тіркелу қабылданбады"
        self.add_log(None, target["username"], action, entity="user", entity_id=uid,
                     before=str(target["is_active"]), after=str(int(active)))

    def reset_password(self, uid) -> str:
        """Сброс: новый временный пароль, его нужно сменить при входе."""
        self.require("users.manage")
        target = self._guard_manage(uid)
        temp = generate_temp_password()
        self.conn.execute("UPDATE users SET password_hash = ?, must_change_password = 1, "
                          "failed_attempts = 0, locked_until = '', updated_at = ? WHERE id = ?",
                          (hash_password(temp), now_ts(), uid))
        self.conn.commit()
        self.add_log(None, target["username"], "Құпиясөз қалпына келтірілді",
                     "Уақытша құпиясөз берілді", entity="user", entity_id=uid)
        return temp

    def unlock_user(self, uid):
        self.require("users.manage")
        target = self._guard_manage(uid)
        self.conn.execute("UPDATE users SET failed_attempts = 0, locked_until = '' WHERE id = ?",
                          (uid,))
        self.conn.commit()
        self.add_log(None, target["username"], "Бұғаттан шығарылды", entity="user", entity_id=uid)

    def grant_superadmin(self, uid, actor_password):
        """Защищённое действие: повторный ввод пароля Суперадмина + запись в журнале."""
        self.require("users.grant_superadmin")
        target = self._guard_manage(uid)
        if not verify_password(actor_password, self._user_row(self.session.user_id)["password_hash"]):
            self.add_log(None, target["username"], "Рұқсат жоқ",
                         "Суперадмин тағайындау: құпиясөз расталмады", entity="auth")
            raise PermissionDenied("Құпиясөз расталмады.")
        if not target["is_active"]:
            raise ValueError("Өшірілген тіркелгіге Суперадмин рөлін беруге болмайды.")
        self.conn.execute("UPDATE users SET role = ?, updated_at = ? WHERE id = ?",
                          (SUPERADMIN, now_ts(), uid))
        self._save_scope(uid, set(), set())
        self.conn.commit()
        self.add_log(None, target["username"], "Суперадмин тағайындалды",
                     f"{ROLE_TITLES[target['role']]} → {ROLE_TITLES[SUPERADMIN]}",
                     entity="user", entity_id=uid, before=target["role"], after=SUPERADMIN)

    # ======================================= почта, профиль, коды подтверждения
    def _check_email(self, email, required=False, exclude_uid=None) -> str:
        email = (email or "").strip()
        if not email:
            if required:
                raise ValueError("Электрондық поштаны енгізіңіз.")
            return ""
        if not mailer.valid_email(email):
            raise ValueError("Электрондық пошта пішімі қате (мысалы, name@mail.kz).")
        row = self.conn.execute("SELECT id FROM users WHERE LOWER(email) = LOWER(?)",
                                (email,)).fetchone()
        if row is not None and row["id"] != exclude_uid:
            raise ValueError("Бұл электрондық пошта басқа тіркелгіге тіркелген.")
        return email

    def mail_config(self) -> dict:
        rows = self.conn.execute(
            f"SELECT key, value FROM settings WHERE key IN ({', '.join('?' * len(mailer.MAIL_KEYS))})",
            mailer.MAIL_KEYS)
        config = {k: "" for k in mailer.MAIL_KEYS}
        config["mail_provider"] = "gmail"
        config.update({r["key"]: r["value"] for r in rows})
        return config

    def mail_ready(self) -> bool:
        return mailer.is_configured(self.mail_config())

    def set_mail_settings(self, values: dict):
        """Настройки почты (Суперадмин). Ключи и пароли в журнал не пишутся."""
        self.require("settings.manage", "mail")
        old = self.mail_config()
        if values.get("mail_provider", old["mail_provider"]) not in mailer.PROVIDERS:
            raise ValueError("Белгісіз пошта қызметі.")
        if values.get("smtp_port") and not str(values["smtp_port"]).isdigit():
            raise ValueError("SMTP порты сан болуы керек.")
        if values.get("smtp_sender") and not mailer.valid_email(values["smtp_sender"]):
            raise ValueError("Жіберушінің поштасы қате.")
        secret = {"brevo_api_key", "smtp_password"}
        changed = []
        for key in mailer.MAIL_KEYS:
            if key in values and str(values[key]) != old[key]:
                self.conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                                  (key, str(values[key])))
                changed.append(key)
        if "login_2fa" in values:
            flag = "1" if values["login_2fa"] else "0"
            if str(self.get_setting("login_2fa")) != flag:
                self.conn.execute("UPDATE settings SET value = ? WHERE key = 'login_2fa'", (flag,))
                changed.append("login_2fa")
        self.conn.commit()
        if changed:
            details = ", ".join(k if k in secret else f"{k}: {values.get(k, '')}" for k in changed)
            self.add_log(None, "mail", "Пошта баптаулары өзгертілді", details, entity="system")

    def send_test_email(self, to):
        self.require("settings.manage", "mail")
        self._send(to, "InfraWatch AI 360 — сынақ хат",
                   "Пошта баптаулары дұрыс: InfraWatch AI 360 хаттарды жібере алады.")
        self.add_log(None, to, "Сынақ хат жіберілді", entity="system")

    def _send(self, to, subject, body, attachments=()):
        return mailer.send_mail(self.mail_config(), to, subject, body, attachments)

    # --------------------------------------------------- коды из письма
    PURPOSE_TEXT = {
        "login": ("кіру коды", "жүйеге кіруді растау"),
        "reset": ("қалпына келтіру коды", "құпиясөзді қалпына келтіру"),
        "register": ("тіркелу коды", "электрондық поштаны растау"),
    }

    def _issue_code(self, purpose, email, user_id=None):
        """Создаёт 6-значный код (в базе — только хеш) и отправляет его на почту."""
        code = f"{secrets.randbelow(10 ** 6):06d}"
        expires = ts_seconds(datetime.now() + timedelta(minutes=self.CODE_MINUTES))
        title, action = self.PURPOSE_TEXT[purpose]
        body = (f"Сәлеметсіз бе!\n\nInfraWatch AI 360: {action}.\n"
                f"Сіздің кодыңыз: {code}\n\n"
                f"Код {self.CODE_MINUTES} минут жарамды және бір рет қолданылады. "
                "Егер сіз сұрамасаңыз, хатты елемеңіз және кодты ешкімге айтпаңыз.")
        self._send(email, f"InfraWatch AI 360 — {title}: {code}", body)
        self.conn.execute("UPDATE email_codes SET used = 1 WHERE purpose = ? AND used = 0 AND "
                          "(user_id = ? OR LOWER(email) = LOWER(?))", (purpose, user_id, email))
        self.conn.execute(
            "INSERT INTO email_codes (purpose, user_id, email, code_hash, expires_at, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (purpose, user_id, email, hash_password(code), expires, now_ts()))
        self.conn.commit()

    def _check_code(self, purpose, code, user_id=None, email=None):
        if user_id is not None:
            row = self.conn.execute(
                "SELECT * FROM email_codes WHERE purpose = ? AND user_id = ? AND used = 0 "
                "ORDER BY id DESC LIMIT 1", (purpose, user_id)).fetchone()
        else:
            row = self.conn.execute(
                "SELECT * FROM email_codes WHERE purpose = ? AND LOWER(email) = LOWER(?) AND "
                "used = 0 ORDER BY id DESC LIMIT 1", (purpose, email or "")).fetchone()
        if row is None or row["expires_at"] < ts_seconds():
            raise ValueError("Код жарамсыз немесе мерзімі өтті. Жаңа код сұраңыз.")
        if row["attempts"] >= self.CODE_ATTEMPTS:
            raise ValueError("Код енгізу әрекеттері таусылды. Жаңа код сұраңыз.")
        if not verify_password((code or "").strip(), row["code_hash"]):
            self.conn.execute("UPDATE email_codes SET attempts = attempts + 1 WHERE id = ?",
                              (row["id"],))
            self.conn.commit()
            left = self.CODE_ATTEMPTS - row["attempts"] - 1
            raise ValueError(f"Код қате. Қалған әрекет: {left}.")
        self.conn.execute("UPDATE email_codes SET used = 1 WHERE id = ?", (row["id"],))
        self.conn.commit()

    def send_registration_code(self, email):
        """Регистрация: код на указанную почту, чтобы подтвердить, что она настоящая."""
        email = self._check_email(email, required=True)
        self._issue_code("register", email)
        self.add_log(None, mask_email(email), "Тіркелу коды жіберілді", entity="auth")

    # ----------------------------------------------------------- профиль
    def get_profile(self):
        """Данные профиля вошедшего пользователя."""
        if self.session is None:
            raise PermissionDenied("Алдымен жүйеге кіріңіз.")
        row = self._user_row(self.session.user_id)
        sites, eqs = self.user_scope(row["id"])
        scope = "Барлық нысандар" if row["role"] == SUPERADMIN else self._scope_text(sites, eqs)
        return {**dict(row), "scope": scope, "role_title": ROLE_TITLES[row["role"]]}

    def update_profile(self, full_name, email):
        """Пользователь меняет своё имя и почту (роль и область — только администратор)."""
        if self.session is None:
            raise PermissionDenied("Алдымен жүйеге кіріңіз.")
        uid = self.session.user_id
        row = self._user_row(uid)
        full_name = full_name.strip()
        if not full_name:
            raise ValueError("Аты-жөнін енгізіңіз.")
        email = self._check_email(email, exclude_uid=uid)
        changes = []
        if full_name != row["full_name"]:
            changes.append(f"Аты-жөні: {row['full_name']} → {full_name}")
        if email != (row["email"] or ""):
            changes.append(f"Пошта: {row['email'] or '—'} → {email or '—'}")
        if not changes:
            return False
        self.conn.execute("UPDATE users SET full_name = ?, email = ?, updated_at = ? WHERE id = ?",
                          (full_name, email, now_ts(), uid))
        self.conn.commit()
        s = self.session
        self.session = Session(s.user_id, s.username, full_name, s.role, s.sites, s.equipment_ids)
        self.add_log(None, s.username, "Профиль өзгертілді", "; ".join(changes), entity="user",
                     entity_id=uid, before=f"{row['full_name']}; {row['email'] or ''}",
                     after=f"{full_name}; {email}")
        return True

    # ------------------------------------------------ восстановление пароля
    def _find_by_login_or_email(self, key):
        return self.conn.execute(
            "SELECT * FROM users WHERE username = ? OR (email <> '' AND LOWER(email) = LOWER(?))",
            (key, key)).fetchone()

    def request_password_reset(self, login_or_email):
        """Отправляет код на почту учётки. Ответ одинаков для любых логинов."""
        key = (login_or_email or "").strip()
        if not key:
            raise ValueError("Логинді немесе электрондық поштаны енгізіңіз.")
        if not self.mail_ready():
            raise mailer.MailError("Пошта бапталмаған — код жіберу мүмкін емес. Әкімшіге "
                                   "хабарласыңыз.")
        row = self._find_by_login_or_email(key)
        if row is None or not row["is_active"] or not row["email"]:
            self.add_log(None, key[:64], "Қалпына келтіру сұралды",
                         "Тіркелгі табылмады немесе поштасы жоқ", entity="auth")
            return
        self._issue_code("reset", row["email"], row["id"])
        self.add_log(None, row["username"], "Қалпына келтіру коды жіберілді",
                     mask_email(row["email"]), entity="auth", entity_id=row["id"])

    def reset_password_with_code(self, login_or_email, code, new_password):
        row = self._find_by_login_or_email((login_or_email or "").strip())
        if row is None:
            raise ValueError("Код жарамсыз немесе мерзімі өтті. Жаңа код сұраңыз.")
        problem = password_problem(new_password)
        if problem:
            raise ValueError(problem)
        try:
            self._check_code("reset", code, user_id=row["id"])
        except ValueError:
            self.add_log(None, row["username"], "Қалпына келтіру сәтсіз", "Қате немесе ескі код",
                         entity="auth", entity_id=row["id"])
            raise
        self.conn.execute("UPDATE users SET password_hash = ?, must_change_password = 0, "
                          "failed_attempts = 0, locked_until = '', updated_at = ? WHERE id = ?",
                          (hash_password(new_password), now_ts(), row["id"]))
        self.conn.commit()
        self.add_log(None, row["username"], "Құпиясөз қалпына келтірілді",
                     "Поштаға жіберілген код арқылы", entity="user", entity_id=row["id"])
        return row["username"]

    def send_report_email(self, to, subject, body, attachment):
        """Отправка готового отчёта (PDF/Excel) на почту."""
        self.require("reports.export", "email")
        self._send(to, subject, body, [attachment])
        self.add_log(None, to.strip(), "Есеп поштаға жіберілді", subject, entity="report")
