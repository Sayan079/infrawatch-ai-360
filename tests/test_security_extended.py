"""Extended security and SQLite persistence tests."""

import os
import tempfile
import unittest

from auth import hash_password, verify_password
from database import Database


class PasswordSecurityTests(unittest.TestCase):

    def test_password_hashing(self):
        password = "SecureTest123"
        stored = hash_password(password)

        self.assertNotEqual(stored, password)
        self.assertTrue(verify_password(password, stored))

    def test_unique_password_salts(self):
        password = "SecureTest123"

        first = hash_password(password)
        second = hash_password(password)

        self.assertNotEqual(first, second)
        self.assertTrue(verify_password(password, first))
        self.assertTrue(verify_password(password, second))

    def test_wrong_password_rejected(self):
        stored = hash_password("SecureTest123")

        self.assertFalse(
            verify_password("WrongPassword123", stored)
        )

    def test_invalid_hash_rejected(self):
        self.assertFalse(
            verify_password("SecureTest123", "invalid-hash")
        )


class DatabaseSecurityTests(unittest.TestCase):

    def test_logout_clears_session(self):
        db = Database(":memory:")
        self.addCleanup(db.close)

        db.create_first_superadmin(
            "root", "Test Administrator", "SecureTest123"
        )

        db.authenticate("root", "SecureTest123")
        self.assertIsNotNone(db.session)

        db.logout()
        self.assertIsNone(db.session)

    def test_database_persistence(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "persistence.db")

            db = Database(path)

            try:
                eid = db.add_equipment({
                    "code": "TEST-900",
                    "name": "Test Equipment",
                    "type": "Сорғы",
                    "site": "Астана №1",
                    "p_min": 1.0,
                    "p_max": 5.0,
                    "t_min": 10.0,
                    "t_max": 80.0
                })
            finally:
                db.close()

            reopened = Database(path)

            try:
                item = reopened.get_equipment(eid)
                self.assertIsNotNone(item)
                self.assertEqual(item["code"], "TEST-900")
                self.assertEqual(item["name"], "Test Equipment")
            finally:
                reopened.close()

    def test_archive_and_restore(self):
        db = Database(":memory:")
        self.addCleanup(db.close)

        eid = db.list_equipment()[0]["id"]
        original_count = len(db.list_equipment())

        db.archive_equipment(eid, True)
        self.assertEqual(
            len(db.list_equipment()), original_count - 1
        )

        db.archive_equipment(eid, False)
        self.assertEqual(
            len(db.list_equipment()), original_count
        )

    def test_database_instance_isolation(self):
        first = Database(":memory:")
        second = Database(":memory:")

        self.addCleanup(first.close)
        self.addCleanup(second.close)

        original_count = len(second.list_equipment())

        first.add_equipment({
            "code": "ISO-999",
            "name": "Isolation Test",
            "type": "Сорғы",
            "site": "Астана №1",
            "p_min": 1.0,
            "p_max": 5.0,
            "t_min": 10.0,
            "t_max": 80.0
        })

        self.assertEqual(
            len(first.list_equipment()), original_count + 1
        )
        self.assertEqual(
            len(second.list_equipment()), original_count
        )
        self.assertFalse(second.code_exists("ISO-999"))


if __name__ == "__main__":
    unittest.main()
