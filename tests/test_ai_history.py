"""Tests for persistent AI analysis history."""

import os
import tempfile
import unittest

from database import Database
from auth import PermissionDenied


def sample_result():
    return {
        "ok": True,
        "level": "Сыни",
        "prob_score": 5,
        "proba": [0.0, 0.0, 0.0, 1.0],
        "n": 48,
        "out_count": 20,
        "anomaly_idx": [1, 2, 3],
        "forecast": ["Pressure forecast"],
        "explanation": ["Test explanation"],
        "recommendation": "Maintenance required",
        "overdue": False
    }


class AIHistoryTests(unittest.TestCase):

    def setUp(self):
        self.db = Database(":memory:")
        self.eid = self.db.list_equipment()[0]["id"]

    def tearDown(self):
        self.db.close()

    def test_save_and_retrieve(self):
        result = sample_result()
        history_id = self.db.save_ai_analysis(
            self.eid, result
        )

        record = self.db.get_ai_history(self.eid)[0]

        self.assertEqual(record["id"], history_id)
        self.assertEqual(record["prob_score"], 5)
        self.assertEqual(
            record["probabilities"], result["proba"]
        )
        self.assertEqual(
            record["forecast"], result["forecast"]
        )

    def test_newest_analysis_first(self):
        first = self.db.save_ai_analysis(
            self.eid, sample_result()
        )
        second = self.db.save_ai_analysis(
            self.eid, sample_result()
        )

        history = self.db.get_ai_history(self.eid)

        self.assertEqual(
            [row["id"] for row in history],
            [second, first]
        )

    def test_history_limit(self):
        for _ in range(3):
            self.db.save_ai_analysis(
                self.eid, sample_result()
            )

        self.assertEqual(
            len(self.db.get_ai_history(self.eid, limit=2)),
            2
        )

    def test_failed_analysis_not_saved(self):
        with self.assertRaises(ValueError):
            self.db.save_ai_analysis(
                self.eid, {"ok": False}
            )

        self.assertEqual(
            self.db.get_ai_history(self.eid), []
        )

    def test_history_persistence(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "history.db")

            db = Database(path)
            eid = db.list_equipment()[0]["id"]
            db.save_ai_analysis(eid, sample_result())
            db.close()

            reopened = Database(path)

            try:
                self.assertEqual(
                    len(reopened.get_ai_history(eid)), 1
                )
            finally:
                reopened.close()

    def test_schema_migration(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "old.db")

            db = Database(path)
            count = len(db.list_equipment())

            db.conn.execute(
                "DROP TABLE ai_analysis_history"
            )
            db.conn.commit()
            db.close()

            reopened = Database(path)

            try:
                self.assertEqual(
                    len(reopened.list_equipment()), count
                )

                eid = reopened.list_equipment()[0]["id"]

                reopened.save_ai_analysis(
                    eid, sample_result()
                )

                self.assertEqual(
                    len(reopened.get_ai_history(eid)), 1
                )
            finally:
                reopened.close()

    def test_history_access_permissions(self):
        self.db.save_ai_analysis(
            self.eid, sample_result()
        )

        self.db.create_first_superadmin(
            "root", "Administrator", "Secret123"
        )
        self.db.authenticate("root", "Secret123")

        _, password = self.db.create_user(
            "history.analyst",
            "Test Analyst",
            "analyst",
            ["Астана №1"]
        )

        self.db.logout()
        self.db.authenticate(
            "history.analyst", password
        )
        self.db.change_password(
            password, "NewPass123"
        )

        with self.assertRaises(PermissionDenied):
            self.db.get_ai_history(self.eid)

        with self.assertRaises(PermissionDenied):
            self.db.save_ai_analysis(
                self.eid, sample_result()
            )


if __name__ == "__main__":
    unittest.main()
