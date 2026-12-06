"""Tests for advanced equipment search, filtering and sorting."""

import unittest
from datetime import date, timedelta

from database import Database


class EquipmentManagementTests(unittest.TestCase):

    def setUp(self):
        self.db = Database(":memory:")
        self.equipment = self.db.list_equipment()
        self.eid = self.equipment[0]["id"]

    def tearDown(self):
        self.db.close()

    def test_search_manufacturer(self):
        eq = self.equipment[0]
        rows = self.db.list_equipment(
            search=eq["manufacturer"]
        )
        self.assertIn(eq["id"], [r["id"] for r in rows])

    def test_search_model(self):
        eq = self.equipment[0]
        rows = self.db.list_equipment(search=eq["model"])
        self.assertIn(eq["id"], [r["id"] for r in rows])

    def test_search_responsible(self):
        eq = self.equipment[0]
        rows = self.db.list_equipment(
            search=eq["responsible"]
        )
        self.assertIn(eq["id"], [r["id"] for r in rows])

    def test_risk_sort_ascending(self):
        rows = self.db.list_equipment(sort_by="risk")
        scores = [r["prob"] * r["impact"] for r in rows]
        self.assertEqual(scores, sorted(scores))

    def test_risk_sort_descending(self):
        rows = self.db.list_equipment(
            sort_by="risk", descending=True
        )
        scores = [r["prob"] * r["impact"] for r in rows]
        self.assertEqual(
            scores, sorted(scores, reverse=True)
        )

    def test_equipment_code_sort(self):
        rows = self.db.list_equipment(sort_by="code")
        codes = [r["code"].casefold() for r in rows]
        self.assertEqual(codes, sorted(codes))

    def test_maintenance_filters(self):
        today = date.today()

        scenarios = [
            ("overdue", today - timedelta(days=1)),
            ("upcoming", today + timedelta(days=3)),
            ("scheduled", today + timedelta(days=30)),
            ("unscheduled", None)
        ]

        for mode, deadline in scenarios:
            with self.subTest(mode=mode):
                value = deadline.isoformat() if deadline else ""

                self.db.conn.execute(
                    "UPDATE equipment SET next_service = ? WHERE id = ?",
                    (value, self.eid)
                )
                self.db.conn.commit()

                rows = self.db.list_equipment(maintenance=mode)

                self.assertIn(
                    self.eid, [r["id"] for r in rows]
                )

                for other_mode, _ in scenarios:
                    if other_mode != mode:
                        other_rows = self.db.list_equipment(
                            maintenance=other_mode
                        )
                        self.assertNotIn(
                            self.eid,
                            [r["id"] for r in other_rows]
                        )

    def test_combined_filters(self):
        eq = self.equipment[0]

        rows = self.db.list_equipment(
            site=eq["site"],
            type_=eq["type"],
            risk=eq["risk_level"],
            sort_by="risk",
            descending=True
        )

        self.assertTrue(rows)

        for row in rows:
            self.assertEqual(row["site"], eq["site"])
            self.assertEqual(row["type"], eq["type"])
            self.assertEqual(
                row["risk_level"], eq["risk_level"]
            )

    def test_invalid_sort_field(self):
        with self.assertRaises(ValueError):
            self.db.list_equipment(
                sort_by="invalid_field"
            )

    def test_empty_search_results(self):
        rows = self.db.list_equipment(
            search="NON_EXISTENT_EQUIPMENT_999"
        )
        self.assertEqual(rows, [])


if __name__ == "__main__":
    unittest.main()
