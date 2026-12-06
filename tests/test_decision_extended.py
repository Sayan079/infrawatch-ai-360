"""Extended tests for risk assessment and TOPSIS."""

import unittest
import numpy as np

from decision import risk_score, risk_level, topsis, build_matrix


class ExtendedRiskTests(unittest.TestCase):

    def test_all_risk_combinations(self):
        for p in range(1, 6):
            for i in range(1, 6):
                with self.subTest(p=p, i=i):
                    self.assertEqual(risk_score(p, i), p * i)

    def test_invalid_risk_values(self):
        for p, i in [(0, 3), (6, 3), (3, 0),
                     (3, 6), (-1, 2), (2, -1)]:
            with self.subTest(p=p, i=i):
                with self.assertRaises(ValueError):
                    risk_score(p, i)

    def test_risk_level_boundaries(self):
        expected = {
            1: "Төмен",
            4: "Төмен",
            5: "Орташа",
            9: "Орташа",
            10: "Жоғары",
            15: "Жоғары",
            16: "Сыни",
            25: "Сыни",
        }
        for score, level in expected.items():
            self.assertEqual(risk_level(score), level)


class ExtendedTopsisTests(unittest.TestCase):

    def test_normalized_weights(self):
        result = topsis(
            [[1, 9], [3, 5]], [2, 6], [False, True]
        )
        np.testing.assert_allclose(
            result["weights"], [0.25, 0.75]
        )

    def test_weight_scaling(self):
        matrix = [[1, 2], [3, 8], [4, 10]]
        first = topsis(matrix, [1, 3], [False, True])
        second = topsis(matrix, [10, 30], [False, True])
        np.testing.assert_allclose(
            first["closeness"], second["closeness"]
        )
        self.assertEqual(first["ranking"], second["ranking"])

    def test_identical_alternatives(self):
        result = topsis(
            [[5, 5], [5, 5], [5, 5]],
            [1, 1], [False, True]
        )
        np.testing.assert_allclose(
            result["closeness"], [0.5, 0.5, 0.5]
        )
        self.assertEqual(result["ranking"], [0, 1, 2])

    def test_zero_criterion_column(self):
        result = topsis(
            [[0, 2], [0, 5], [0, 8]],
            [1, 1], [False, True]
        )
        self.assertTrue(
            np.isfinite(result["closeness"]).all()
        )
        self.assertEqual(result["best"], 2)

    def test_negative_weights(self):
        with self.assertRaises(ValueError):
            topsis(
                [[1, 2], [3, 4]], [-1, 2], [True, True]
            )

    def test_closeness_range(self):
        result = topsis(
            [[2, 6], [5, 8], [7, 9]],
            [0.4, 0.6], [False, True]
        )
        scores = result["closeness"]
        self.assertTrue(np.isfinite(scores).all())
        self.assertTrue(
            ((scores >= 0) & (scores <= 1)).all()
        )

    def test_ai_probability_matrix(self):
        matrix = build_matrix([0.25, 0.25, 0.25, 0.25])
        self.assertEqual(np.asarray(matrix).shape, (3, 4))
        np.testing.assert_allclose(
            [row[2] for row in matrix],
            [43.8, 63.8, 81.2],
            atol=0.01
        )


if __name__ == "__main__":
    unittest.main()
