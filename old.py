from __future__ import annotations

from typing import Any

from config import DEFAULT_LOFPO_TARGET, DEFAULT_MAX_ITER, DEFAULT_POLICY
from heuristics.candidates import apply_candidate, generate_candidates
from models.lower_layer import solve_lower_layer


def retro_candidates_loop(
    system: dict[str, Any],
    selected_ids: list[str],
    lofpo_target: float = DEFAULT_LOFPO_TARGET,
    max_iter: int = DEFAULT_MAX_ITER,
    policy: str = DEFAULT_POLICY,
) -> list[dict[str, Any]]:
    """Run the candidate heuristic until both LOFPO metrics meet the target.

    Candidate application updates ``system`` and ``selected_ids`` in place.
    """
    if not 0.0 <= lofpo_target <= 1.0:
        raise ValueError("lofpo_target must be between 0 and 1.")
    if max_iter < 1:
        raise ValueError("max_iter must be at least 1.")

    history: list[dict[str, Any]] = []

    for iteration in range(1, max_iter + 1):
        result = solve_lower_layer(
            system=system,
            selected_ids=selected_ids,
            policy=policy,
            total_points=None,
            export_results=False,
            scenario_name=f"old_iteration_{iteration}",
        )
        if not isinstance(result, tuple) or len(result) != 7:
            raise ValueError(
                "solve_lower_layer must return seven elements: model, "
                "objective, df_final, status, flex_metrics, cost_dict and "
                "scenario."
            )

        _model, objective, df_final, status, flex_metrics, _cost_dict, scenario = (
            result
        )
        if status not in ("optimal", "gaplimit"):
            raise RuntimeError(
                f"Lower layer ended with status {status!r} in iteration "
                f"{iteration}; no candidates can be evaluated."
            )
        if df_final is None or flex_metrics is None:
            raise RuntimeError(
                f"Lower layer returned no operation results or flexibility "
                f"metrics in iteration {iteration}."
            )

        lofpo_up = flex_metrics.get("LOFPO_up_mean")
        lofpo_down = flex_metrics.get("LOFPO_down_mean")
        if lofpo_up is None or lofpo_down is None:
            raise KeyError(
                "Expected LOFPO_up_mean and LOFPO_down_mean in flex_metrics."
            )
        lofpo_up = float(lofpo_up)
        lofpo_down = float(lofpo_down)

        row: dict[str, Any] = {
            "iteration": iteration,
            "selected_ids": list(selected_ids),
            "scenario": scenario,
            "status": status,
            "objective": objective,
            "LOFPO_up_mean": lofpo_up,
            "LOFPO_down_mean": lofpo_down,
            "candidate_applied": None,
        }
        history.append(row)

        if lofpo_up < lofpo_target and lofpo_down < lofpo_target:
            row["stop_reason"] = "lofpo_target_reached"
            break
        if iteration == max_iter:
            row["stop_reason"] = "max_iter_reached"
            break

        candidates = generate_candidates(system, df_final, selected_ids)
        if not candidates:
            row["stop_reason"] = "no_candidates"
            break

        candidate = candidates[0]
        apply_candidate(system, selected_ids, candidate)
        row["candidate_applied"] = candidate["type"]

    return history
