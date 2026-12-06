"""Tests for advanced dashboard AI analytics."""

import unittest

from database import Database
from test_ai_history import sample_result


class DashboardAnalyticsTests(unittest.TestCase):

    def setUp(self):
        self.db = Database(":memory:")
        self.equipment = self.db.list_equipment()
        self.eid = self.equipment[0]["id"]

    def tearDown(self):
        self.db.close()

    def save(self, eid, score):
        result = sample_result()
        result["prob_score"] = score
        return self.db.save_ai_analysis(eid, result)

    def test_empty_dashboard(self):
        stats = self.db.get_ai_dashboard_stats()

        self.assertEqual(stats["total"], 0)
        self.assertEqual(stats["analyzed"], 0)
        self.assertEqual(stats["average_score"], 0)
        self.assertEqual(stats["recent"], [])
        self.assertEqual(stats["trend"], [])

    def test_total_analysis_count(self):
        self.save(self.eid, 2)
        self.save(self.eid, 4)
        self.save(self.eid, 5)

        stats = self.db.get_ai_dashboard_stats()

        self.assertEqual(stats["total"], 3)

    def test_unique_equipment_count(self):
        second_id = self.equipment[1]["id"]

        self.save(self.eid, 3)
        self.save(self.eid, 4)
        self.save(second_id, 2)

        stats = self.db.get_ai_dashboard_stats()

        self.assertEqual(stats["total"], 3)
        self.assertEqual(stats["analyzed"], 2)

    def test_average_uses_latest_analysis(self):
        second_id = self.equipment[1]["id"]

        self.save(self.eid, 1)
        self.save(self.eid, 5)
        self.save(second_id, 3)

        stats = self.db.get_ai_dashboard_stats()

        self.assertEqual(stats["average_score"], 4.0)

    def test_recent_analysis_limit(self):
        for _ in range(10):
            self.save(self.eid, 3)

        stats = self.db.get_ai_dashboard_stats()

        self.assertEqual(len(stats["recent"]), 6)

        ids = [row["id"] for row in stats["recent"]]

        self.assertEqual(ids, sorted(ids, reverse=True))

    def test_daily_trend(self):
        first = self.save(self.eid, 2)
        second = self.save(self.eid, 4)
        third = self.save(self.eid, 5)

        for analysis_id, day in [
            (first, "2026-12-05"),
            (second, "2026-12-05"),
            (third, "2026-12-06")
        ]:
            self.db.conn.execute(
                """
                UPDATE ai_analysis_history
                SET created_at = ?
                WHERE id = ?
                """,
                (day + "T12:00:00", analysis_id)
            )

        self.db.conn.commit()

        trend = self.db.get_ai_dashboard_stats()["trend"]

        self.assertEqual(len(trend), 2)
        self.assertEqual(trend[0]["score"], 3.0)
        self.assertEqual(trend[1]["score"], 5.0)

    def test_scoped_dashboard_analytics(self):
        target = next(
            e for e in self.equipment
            if e["site"] == "Астана №1"
        )

        other = next(
            e for e in self.equipment
            if e["site"] != "Астана №1"
        )

        self.save(target["id"], 3)
        self.save(other["id"], 5)

        self.db.create_first_superadmin(
            "root", "Administrator", "Secret123"
        )

        self.db.authenticate("root", "Secret123")

        _, password = self.db.create_user(
            "dashboard.analyst",
            "Dashboard Analyst",
            "analyst",
            ["Астана №1"]
        )

        self.db.logout()

        self.db.authenticate(
            "dashboard.analyst", password
        )

        self.db.change_password(
            password, "NewPass123"
        )

        stats = self.db.get_ai_dashboard_stats()

        self.assertEqual(stats["total"], 1)
        self.assertEqual(stats["analyzed"], 1)
        self.assertEqual(stats["average_score"], 3)
        self.assertEqual(
            stats["recent"][0]["equipment_id"],
            target["id"]
        )

    def test_dashboard_without_telemetry_permission(self):
        self.save(self.eid, 5)

        self.db.create_first_superadmin(
            "root", "Administrator", "Secret123"
        )

        self.db.authenticate("root", "Secret123")

        _, password = self.db.create_user(
            "dashboard.auditor",
            "Dashboard Auditor",
            "auditor",
            [self.equipment[0]["site"]]
        )

        self.db.logout()

        self.db.authenticate(
            "dashboard.auditor", password
        )

        self.db.change_password(
            password, "NewPass123"
        )

        stats = self.db.get_ai_dashboard_stats()

        self.assertEqual(stats["total"], 0)
        self.assertEqual(stats["recent"], [])
        self.assertEqual(stats["trend"], [])


if __name__ == "__main__":
    unittest.main()
