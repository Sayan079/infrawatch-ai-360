"""Tests for database backup, validation and recovery."""

import tempfile
import unittest
import sqlite3
import stat

from pathlib import Path

from database import Database
from auth import PermissionDenied
from test_ai_history import sample_result


class BackupRecoveryTests(unittest.TestCase):

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)
        self.db = Database(str(self.root / "active.db"))
        self.backup = self.root / "backup.db"
        self.eid = self.db.list_equipment()[0]["id"]

    def tearDown(self):
        self.db.close()
        self.folder.cleanup()

    def test_backup_creation(self):
        self.db.backup(str(self.backup))

        self.assertTrue(self.backup.is_file())
        self.assertGreater(self.backup.stat().st_size, 0)

        self.assertEqual(
            stat.S_IMODE(self.backup.stat().st_mode),
            0o600
        )

    def test_backup_validation(self):
        self.db.backup(str(self.backup))
        info = self.db.validate_backup(str(self.backup))

        self.assertTrue(info["valid"])
        self.assertGreater(info["records"]["equipment"], 0)

    def test_corrupted_backup_rejected(self):
        self.backup.write_text("Not a database")

        with self.assertRaises(ValueError):
            self.db.validate_backup(str(self.backup))

    def test_foreign_database_rejected(self):
        connection = sqlite3.connect(str(self.backup))
        connection.execute("CREATE TABLE unrelated (id INTEGER)")
        connection.commit()
        connection.close()

        with self.assertRaises(ValueError):
            self.db.validate_backup(str(self.backup))

    def test_existing_backup_not_overwritten(self):
        self.db.backup(str(self.backup))
        original = self.backup.read_bytes()

        with self.assertRaises(ValueError):
            self.db.backup(str(self.backup))

        self.assertEqual(self.backup.read_bytes(), original)

    def test_restore_equipment_and_ai_history(self):
        self.db.save_ai_analysis(
            self.eid, sample_result()
        )

        original = self.db.get_equipment(self.eid)["name"]

        self.db.backup(str(self.backup))

        self.db.conn.execute(
            "UPDATE equipment SET name = ? WHERE id = ?",
            ("Modified equipment", self.eid)
        )

        self.db.conn.execute(
            "DELETE FROM ai_analysis_history"
        )

        self.db.conn.commit()

        result = self.db.restore_backup(str(self.backup))

        self.assertTrue(result["restored"])

        self.assertEqual(
            self.db.get_equipment(self.eid)["name"],
            original
        )

        self.assertEqual(
            len(self.db.get_ai_history(self.eid)), 1
        )

        safety = Path(result["safety_backup"])

        self.assertTrue(safety.is_file())

        connection = sqlite3.connect(str(safety))

        try:
            name = connection.execute(
                "SELECT name FROM equipment WHERE id = ?",
                (self.eid,)
            ).fetchone()[0]

            self.assertEqual(name, "Modified equipment")
        finally:
            connection.close()

    def test_restore_current_database_rejected(self):
        with self.assertRaises(ValueError):
            self.db.restore_backup(self.db.path)

    def test_backup_permissions(self):
        self.db.backup(str(self.backup))

        self.db.create_first_superadmin(
            "root", "Administrator", "Secret123"
        )

        self.db.authenticate("root", "Secret123")

        _, password = self.db.create_user(
            "backup.analyst",
            "Backup Analyst",
            "analyst",
            ["Астана №1"]
        )

        self.db.logout()
        self.db.authenticate("backup.analyst", password)
        self.db.change_password(password, "NewPass123")

        with self.assertRaises(PermissionDenied):
            self.db.backup(str(self.root / "denied.db"))

        with self.assertRaises(PermissionDenied):
            self.db.validate_backup(str(self.backup))

        with self.assertRaises(PermissionDenied):
            self.db.restore_backup(str(self.backup))


if __name__ == "__main__":
    unittest.main()
