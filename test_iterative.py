import unittest
from unittest.mock import patch

import pandas as pd

from heuristics.iterative import evaluate_five_portfolios


class EvaluateFivePortfoliosTests(unittest.TestCase):
    def setUp(self):
        self.system = {
            "UTE": [
                {
                    "id": "unit-1",
                    "Custo": 1.0,
                    "v": 0.0,
                    "life": 10,
                    "Capac": 2.0,
                }
            ],
            "DGer": {
                "alpha_up": 0.0,
                "alpha_down": 0.0,
            },
        }

    @patch("heuristics.iterative.solve_lower_layer")
    def test_infeasible_status_is_recorded_without_cost_breakdown(
        self,
        solve_lower_layer,
    ):
        solve_lower_layer.return_value = (
            None,
            None,
            None,
            "infeasible",
            None,
            None,
            "test",
        )

        results = evaluate_five_portfolios(
            official_portfolio=["unit-1"],
            number_of_portfolios=1,
            planning_system=self.system,
        )

        self.assertEqual(results[0]["status"], "infeasible")
        self.assertIsNone(results[0]["z2_window_reais"])

    @patch("heuristics.iterative.solve_lower_layer")
    def test_optimal_status_annualizes_cost(self, solve_lower_layer):
        solve_lower_layer.return_value = (
            None,
            42.0,
            pd.DataFrame({"value": [1, 2]}),
            "optimal",
            {"LOFPO_up_mean": 0.1},
            {"pos-Custo total": 42.0},
            "test",
        )

        results = evaluate_five_portfolios(
            official_portfolio=["unit-1"],
            number_of_portfolios=1,
            planning_system=self.system,
        )

        self.assertEqual(results[0]["z2_window_reais"], 42.0)
        self.assertAlmostEqual(
            results[0]["z2_annual_million_reais"],
            42.0 * 8760.0 / 2 / 1_000_000.0,
        )


if __name__ == "__main__":
    unittest.main()
