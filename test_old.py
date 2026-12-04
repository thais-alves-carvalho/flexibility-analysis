import unittest
from unittest.mock import patch

import pandas as pd

from old import retro_candidates_loop


class RetroCandidatesLoopTests(unittest.TestCase):
    @patch("old.generate_candidates")
    @patch("old.solve_lower_layer")
    def test_stops_when_both_lofpo_metrics_are_below_target(
        self,
        solve_lower_layer,
        generate_candidates,
    ):
        solve_lower_layer.return_value = (
            None,
            1.0,
            pd.DataFrame({"value": [1]}),
            "optimal",
            {"LOFPO_up_mean": 0.09, "LOFPO_down_mean": 0.08},
            {},
            "test",
        )

        history = retro_candidates_loop(
            system={},
            selected_ids=["unit-1"],
            lofpo_target=0.1,
        )

        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["stop_reason"], "lofpo_target_reached")
        generate_candidates.assert_not_called()

    @patch("old.apply_candidate")
    @patch("old.generate_candidates")
    @patch("old.solve_lower_layer")
    def test_continues_when_either_lofpo_metric_is_at_target(
        self,
        solve_lower_layer,
        generate_candidates,
        apply_candidate,
    ):
        solve_lower_layer.return_value = (
            None,
            1.0,
            pd.DataFrame({"value": [1]}),
            "optimal",
            {"LOFPO_up_mean": 0.09, "LOFPO_down_mean": 0.1},
            {},
            "test",
        )
        generate_candidates.return_value = [{"type": "add_UTE"}]

        history = retro_candidates_loop(
            system={},
            selected_ids=["unit-1"],
            lofpo_target=0.1,
            max_iter=2,
        )

        self.assertEqual(len(history), 2)
        self.assertEqual(history[0]["candidate_applied"], "add_UTE")
        apply_candidate.assert_called_once()


if __name__ == "__main__":
    unittest.main()
