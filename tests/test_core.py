"""Автотесты ядра: база данных, матрица рисков, TOPSIS, ИИ и отчёты.

Запуск из папки проекта:  python -m unittest discover -s tests -v
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import reports
from ai_engine import AIEngine
from database import Database, to_display, to_iso
from decision import build_matrix, risk_level, risk_score, topsis


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")

    def tearDown(self):
        self.db.close()

    def new_item(self, code="X-001"):
        return {"code": code, "name": "Сынақ сорғысы", "type": "Сорғы", "site": "Астана №1",
                "p_min": 1.0, "p_max": 5.0, "t_min": 10.0, "t_max": 80.0}

    def test_seed_has_ten_records(self):
        rows = self.db.list_equipment()
        self.assertEqual(len(rows), 10)
        self.assertEqual(rows[0]["code"], "P-204")
        self.assertEqual(rows[-1]["code"], "G-033")
        self.assertEqual(rows[0]["risk_level"], "Сыни")
        self.assertEqual(len(self.db.get_telemetry(rows[0]["id"])), 48)

    def test_add_update_delete(self):
        eid = self.db.add_equipment(self.new_item())
        self.assertEqual(len(self.db.list_equipment()), 11)
        data = dict(self.db.get_equipment(eid))
        data["name"] = "Жаңа атау"
        self.db.update_equipment(eid, data)
        self.assertEqual(self.db.get_equipment(eid)["name"], "Жаңа атау")
        self.assertIn("Жаңа атау", self.db.list_log(eid)[0]["details"])
        self.db.delete_equipment(eid)
        self.assertIsNone(self.db.get_equipment(eid))

    def test_invalid_input_is_rejected(self):
        with self.assertRaises(ValueError):                 # код уже существует
            self.db.add_equipment(self.new_item("p-204"))
        with self.assertRaises(ValueError):                 # пустое обязательное поле
            self.db.add_equipment({**self.new_item(), "name": "  "})
        with self.assertRaises(ValueError):                 # min больше max
            self.db.add_equipment({**self.new_item(), "p_min": 9.0})

    def test_search_and_filters(self):
        self.assertEqual(len(self.db.list_equipment(search="сорғы")), 2)   # без учёта регистра
        self.assertEqual(self.db.list_equipment(search="p-204")[0]["code"], "P-204")
        self.assertEqual(len(self.db.list_equipment(status="Ескерту")), 2)
        self.assertEqual(len(self.db.list_equipment(risk="Төмен")), 4)
        self.assertEqual(len(self.db.list_equipment(type_="Сорғы", risk="Сыни")), 1)

    def test_archive_keeps_record(self):
        eid = self.db.list_equipment()[0]["id"]
        self.db.archive_equipment(eid)
        self.assertEqual(len(self.db.list_equipment()), 9)
        self.assertEqual(len(self.db.list_equipment(include_archived=True)), 10)
        self.assertEqual(len(self.db.get_telemetry(eid)), 48)   # история не потеряна

    def test_task_lifecycle_updates_last_service(self):
        eid = self.db.list_equipment()[3]["id"]
        tid = self.db.add_task({"equipment_id": eid, "work_type": "Тексеру",
                                "assignee": "Е. Тұрсынов", "due_date": "2026-12-01"})
        self.db.set_task_status(tid, "Орындалуда")
        self.db.set_task_status(tid, "Аяқталды")
        task = self.db.get_task(tid)
        self.assertEqual(task["status"], "Аяқталды")
        self.assertEqual(self.db.get_equipment(eid)["last_service"], task["completed_at"])
        with self.assertRaises(ValueError):
            self.db.add_task({"equipment_id": eid, "work_type": "", "assignee": "",
                              "due_date": "2026-12-01"})

    def test_dates(self):
        self.assertEqual(to_iso("20.11.2026"), "2026-11-20")
        self.assertIsNone(to_iso("31.02.2026"))
        self.assertIsNone(to_iso("2026-11-20"))
        self.assertEqual(to_display("2026-11-20"), "20.11.2026")


class AccessTests(unittest.TestCase):
    """Роли, область доступа, вход и журнал."""

    def setUp(self):
        from auth import PermissionDenied, AuthError
        self.Denied, self.AuthError = PermissionDenied, AuthError
        self.db = Database(":memory:")
        self.db.create_first_superadmin("root", "Бас Әкімші", "Secret123")
        self.db.authenticate("root", "Secret123")

    def tearDown(self):
        self.db.close()

    def login_as(self, role, sites=(), eqs=()):
        self.db.session = None
        self.db.authenticate("root", "Secret123")
        uid, temp = self.db.create_user(f"u.{role}", f"Тест {role}", role, sites, eqs)
        self.db.logout()
        session, must_change = self.db.authenticate(f"u.{role}", temp)
        self.assertTrue(must_change)
        self.db.change_password(temp, "NewPass123")
        return uid

    def test_no_default_account_and_hash(self):
        row = self.db.conn.execute("SELECT * FROM users").fetchone()
        self.assertNotIn("Secret123", row["password_hash"])
        with self.assertRaises(self.Denied):
            self.db.create_first_superadmin("x2", "X", "Secret123")
        logs = " ".join(str(tuple(r)) for r in self.db.conn.execute("SELECT * FROM audit_log"))
        self.assertNotIn("Secret123", logs)

    def test_lockout(self):
        self.db.logout()
        for _ in range(5):
            with self.assertRaises(self.AuthError):
                self.db.authenticate("root", "wrong")
        with self.assertRaises(self.AuthError):              # верный пароль, но блокировка
            self.db.authenticate("root", "Secret123")

    def test_scope_limits_everything(self):
        self.login_as("engineer", sites=["Астана №1"])
        rows = self.db.list_equipment()
        self.assertEqual([r["code"] for r in rows], ["C-012"])
        self.assertEqual({t["code"] for t in self.db.list_tasks()}, {"C-012"})
        self.assertEqual(self.db.distinct_values("site"), ["Астана №1"])
        other = self.db.conn.execute("SELECT id FROM equipment WHERE code='P-204'").fetchone()[0]
        self.assertIsNone(self.db.get_equipment(other))
        self.assertEqual(self.db.get_telemetry(other), [])
        with self.assertRaises(self.Denied):
            self.db.set_risk(other, 1, 1)
        self.db.set_risk(rows[0]["id"], 2, 2)                # своё — можно
        with self.assertRaises(self.Denied):
            self.db.delete_equipment(rows[0]["id"])

    def test_role_permissions(self):
        eid = self.db.list_equipment()[0]["id"]
        self.login_as("analyst", sites=["Қарағанды №2"])
        with self.assertRaises(self.Denied):
            self.db.add_telemetry(eid, 5, 50)
        with self.assertRaises(self.Denied):
            self.db.update_equipment(eid, {"p_max": 9.9})
        self.login_as("operator", eqs=[eid])
        self.db.add_telemetry(eid, 5, 50)
        with self.assertRaises(self.Denied):
            self.db.update_equipment(eid, {"p_max": 9.9})   # пределы — нельзя
        tid = self.db.add_task({"equipment_id": eid, "work_type": "Діріл", "assignee": "Инженер",
                                "due_date": "2026-12-01"})
        self.assertEqual(self.db.get_task(tid)["kind"], "request")
        with self.assertRaises(self.Denied):
            self.db.set_task_status(tid, "Аяқталды")
        aid = self.db.list_anomalies()[0]["id"]
        self.db.acknowledge_anomaly(aid)
        self.login_as("auditor", sites=["Қарағанды №2"])
        self.assertTrue(self.db.list_audit())
        with self.assertRaises(self.Denied):
            self.db.add_task({"equipment_id": eid, "work_type": "X", "assignee": "Y",
                              "due_date": "2026-12-01"})

    def test_admin_limits_and_last_superadmin(self):
        root_id = self.db.session.user_id
        admin_id = self.login_as("admin", sites=["Астана №1"])
        with self.assertRaises(self.Denied):
            self.db.create_user("x.admin", "X", "admin", ["Астана №1"])
        with self.assertRaises(self.Denied):
            self.db.create_user("x.eng", "X", "engineer", ["Алматы орталық"])
        uid, _ = self.db.create_user("x.eng", "X", "engineer", ["Астана №1"])
        with self.assertRaises(self.Denied):
            self.db.update_user(admin_id, "Мен", "admin", ["Алматы орталық"])
        with self.assertRaises(self.Denied):
            self.db.set_user_active(root_id, False)
        self.assertEqual({u["id"] for u in self.db.list_users()}, {admin_id, uid})
        self.db.session = None
        self.db.authenticate("root", "Secret123")
        with self.assertRaises(self.Denied):
            self.db.update_user(uid, "X", "superadmin", [])
        self.db.grant_superadmin(uid, "Secret123")
        self.db.set_user_active(uid, False)
        self.db.session = None
        self.db.authenticate("root", "Secret123")
        actions = {r["action"] for r in self.db.list_audit()}
        self.assertTrue({"Суперадмин тағайындалды", "Рұқсат жоқ", "Пайдаланушы құрылды",
                         "Жүйеге кірді", "Құпиясөз өзгертілді"} <= actions)

    def test_self_registration_needs_approval(self):
        self.db.logout()
        uid = self.db.register_user("new.user", "Жаңа Адам", "Hello1234", "new@mail.kz")
        with self.assertRaises(self.AuthError):              # ждёт одобрения
            self.db.authenticate("new.user", "Hello1234")
        self.db.authenticate("root", "Secret123")
        self.assertEqual(self.db.user_status(self.db._user_row(uid)), "Растауды күтуде")
        self.db.update_user(uid, "Жаңа Адам", "user", ["Астана №1"])
        self.db.set_user_active(uid, True)
        self.db.logout()
        session, _ = self.db.authenticate("new.user", "Hello1234")
        self.assertEqual(session.role, "user")
        self.assertEqual(len(self.db.list_equipment()), 1)
        self.assertEqual(self.db.list_tasks(), [])
        with self.assertRaises(self.Denied):
            self.db.add_telemetry(self.db.list_equipment()[0]["id"], 5, 50)

    def capture_mail(self):
        """Подменяет реальную отправку: письма складываются в список."""
        import mailer
        sent = []
        mailer.TEST_TRANSPORT = lambda to, subject, body, att: sent.append((to, subject, body, att))
        self.addCleanup(setattr, mailer, "TEST_TRANSPORT", None)
        return sent

    @staticmethod
    def code_from(mail):
        import re
        return re.search(r"\b(\d{6})\b", mail[2]).group(1)

    def test_profile_and_password_recovery(self):
        sent = self.capture_mail()
        self.assertTrue(self.db.update_profile("Бас Әкімші", "root@mail.kz"))
        self.assertEqual(self.db.get_profile()["email"], "root@mail.kz")
        with self.assertRaises(ValueError):
            self.db.update_profile("Бас Әкімші", "not-an-email")
        self.db.logout()
        self.db.request_password_reset("nobody")
        self.assertEqual(sent, [])                              # чужим письма нет
        self.db.request_password_reset("root@mail.kz")
        self.assertEqual(sent[-1][0], "root@mail.kz")
        code = self.code_from(sent[-1])
        with self.assertRaises(ValueError):
            self.db.reset_password_with_code("root", "000000" if code != "000000" else "111111",
                                             "Fresh1234")
        self.db.reset_password_with_code("root", code, "Fresh1234")
        with self.assertRaises(ValueError):                      # код одноразовый
            self.db.reset_password_with_code("root", code, "Other1234")
        logs = " ".join(str(tuple(r)) for r in self.db.conn.execute("SELECT * FROM audit_log"))
        self.assertNotIn(code, logs)
        self.assertNotIn("Fresh1234", logs)

    def test_login_requires_email_code(self):
        sent = self.capture_mail()
        self.db.update_profile("Бас Әкімші", "root@mail.kz")
        self.db.logout()
        session, _ = self.db.authenticate("root", "Secret123")
        self.assertIsNone(session)                               # без кода входа нет
        self.assertIsNone(self.db.session)
        with self.assertRaises(self.AuthError):
            self.db.complete_login("12345x")
        session, _ = self.db.complete_login(self.code_from(sent[-1]))
        self.assertEqual(session.username, "root")

    def test_registration_confirms_email(self):
        sent = self.capture_mail()
        self.db.logout()
        with self.assertRaises(ValueError):                      # без кода нельзя
            self.db.register_user("new.one", "Жаңа", "Hello1234", "new1@mail.kz", "000000")
        self.db.send_registration_code("new1@mail.kz")
        uid = self.db.register_user("new.one", "Жаңа", "Hello1234", "new1@mail.kz",
                                    self.code_from(sent[-1]))
        self.assertEqual(self.db.user_status(self.db._user_row(uid)), "Растауды күтуде")

    def test_report_email(self):
        sent = self.capture_mail()
        with tempfile.TemporaryDirectory() as folder:
            pdf = os.path.join(folder, "r.pdf")
            reports.export_table_pdf(pdf, "Тәуекел есебі", "Күні", ["Код"], [["P-204"]])
            self.db.send_report_email("boss@mail.kz", "Есеп", "Қоса беріліп отыр", pdf)
            self.assertEqual((sent[-1][0], sent[-1][3]), ("boss@mail.kz", [pdf]))
            with self.assertRaises(ValueError):
                self.db.send_report_email("bad address", "Есеп", "", pdf)
            self.login_as("operator", sites=["Астана №1"])
            with self.assertRaises(self.Denied):
                self.db.send_report_email("boss@mail.kz", "Есеп", "", pdf)

    def test_mail_not_configured_is_clear_error(self):
        import mailer
        with self.assertRaises(mailer.MailError):
            self.db.request_password_reset("root")

    def test_migration_keeps_old_data(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "old.db")
            conn = sqlite3.connect(path)
            conn.executescript("""
                CREATE TABLE audit_log (id INTEGER PRIMARY KEY AUTOINCREMENT, equipment_id INTEGER,
                  code TEXT NOT NULL, ts TEXT NOT NULL, user TEXT NOT NULL, action TEXT NOT NULL,
                  details TEXT DEFAULT '');
                INSERT INTO audit_log (equipment_id, code, ts, user, action)
                  VALUES (1, 'P-204', '2026-11-01 10:00', 'Айдана Сәрсенова', 'Өңделді');""")
            conn.commit()
            conn.close()
            db = Database(path)
            self.assertFalse(db.has_active_users())
            row = db.list_audit()[-1]
            self.assertEqual((row["user"], row["user_id"]), ("Айдана Сәрсенова", None))
            db.close()


class DecisionTests(unittest.TestCase):
    def test_risk_matrix(self):
        self.assertEqual(risk_score(5, 4), 20)
        self.assertEqual([risk_level(r) for r in (1, 4, 5, 9, 10, 15, 16, 25)],
                         ["Төмен", "Төмен", "Орташа", "Орташа",
                          "Жоғары", "Жоғары", "Сыни", "Сыни"])
        with self.assertRaises(ValueError):
            risk_score(0, 6)

    def test_topsis_dominant_alternative_wins(self):
        # Первая альтернатива лучше по обоим критериям → C = 1, последняя → C = 0
        result = topsis([[1, 9], [2, 5], [3, 1]], [0.5, 0.5], [False, True])
        self.assertEqual(result["ranking"], [0, 1, 2])
        self.assertAlmostEqual(result["closeness"][0], 1.0)
        self.assertAlmostEqual(result["closeness"][2], 0.0)

    def test_topsis_weights_change_ranking(self):
        matrix = [[1, 1], [5, 5]]          # дёшево и слабо против дорого и эффективно
        cheap = topsis(matrix, [0.9, 0.1], [False, True])
        strong = topsis(matrix, [0.1, 0.9], [False, True])
        self.assertEqual(cheap["best"], 0)
        self.assertEqual(strong["best"], 1)

    def test_topsis_rejects_bad_input(self):
        with self.assertRaises(ValueError):
            topsis([[1, 2], [3, 4]], [0, 0], [True, True])
        with self.assertRaises(ValueError):
            topsis([[1, -2], [3, 4]], [1, 1], [True, True])

    def test_matrix_depends_on_ai_probabilities(self):
        low = build_matrix([1, 0, 0, 0])
        critical = build_matrix([0, 0, 0, 1])
        self.assertGreater(low[0][2], critical[0][2])       # диагностика полезнее при низком риске
        self.assertGreater(critical[2][2], critical[0][2])  # при критическом — замена


class AITests(unittest.TestCase):
    """Проверка ИИ на трёх разных наборах данных (требование критериев)."""

    @classmethod
    def setUpClass(cls):
        cls.ai = AIEngine()
        cls.db = Database(":memory:")
        cls.eid = cls.db.list_equipment()[4]["id"]          # P-118

    @classmethod
    def tearDownClass(cls):
        cls.db.close()

    def analyze(self, profile):
        self.db.replace_telemetry(self.eid, profile, seed=f"test-{profile}")
        eq = self.db.get_equipment(self.eid)
        return self.ai.analyze(eq, self.db.get_telemetry(self.eid), today="2026-11-14")

    def test_model_quality(self):
        self.assertGreater(self.ai.accuracy, 0.85)

    def test_dataset_1_normal(self):
        result = self.analyze("normal")
        self.assertEqual(result["level"], "Төмен")
        self.assertEqual(result["out_count"], 0)
        self.assertLessEqual(result["prob_score"], 2)

    def test_dataset_2_exceeding_limit(self):
        result = self.analyze("high")
        self.assertIn(result["level"], ("Жоғары", "Сыни"))
        self.assertGreater(result["out_count"], 0)
        self.assertIsNotNone(result["last_out"])

    def test_dataset_3_critical(self):
        result = self.analyze("critical")
        self.assertEqual(result["level"], "Сыни")
        self.assertGreaterEqual(result["prob_score"], 4)
        self.assertEqual(len(result["explanation"]), 5)

    def test_risk_grows_with_severity(self):
        scores = [self.analyze(p)["prob_score"] for p in ("normal", "drift", "critical")]
        self.assertEqual(scores, sorted(scores))
        self.assertLess(scores[0], scores[2])

    def test_not_enough_data(self):
        eid = self.db.add_equipment({"code": "N-001", "name": "Жаңа", "type": "Сорғы",
                                     "site": "Астана №1"})
        result = self.ai.analyze(self.db.get_equipment(eid), [])
        self.assertFalse(result["ok"])


class ReportTests(unittest.TestCase):
    def test_excel_roundtrip_and_pdf(self):
        db = Database(":memory:")
        with tempfile.TemporaryDirectory() as folder:
            xlsx = os.path.join(folder, "registry.xlsx")
            reports.export_equipment_xlsx(xlsx, db.list_equipment())
            other = Database(":memory:")
            added, errors = reports.import_equipment_xlsx(other, xlsx)
            self.assertEqual(added, 0)                      # все коды уже есть
            self.assertEqual(len(errors), 10)
            for row in other.list_equipment():
                other.delete_equipment(row["id"])
            added, errors = reports.import_equipment_xlsx(other, xlsx)
            self.assertEqual((added, errors), (10, []))
            self.assertEqual(other.list_equipment()[0]["next_service"], "2026-11-20")
            other.close()

            pdf = os.path.join(folder, "report.pdf")
            reports.export_table_pdf(pdf, "Тәуекел есебі", "Күні: 14.11.2026",
                                     ["Код", "Жабдық"], [["P-204", "Сорғы агрегаты"]], ["Сыни: 1"])
            self.assertGreater(os.path.getsize(pdf), 1000)
        db.close()


if __name__ == "__main__":
    unittest.main()
