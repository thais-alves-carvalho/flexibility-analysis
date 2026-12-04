from pathlib import Path

import pandas as pd

from config import DEFAULT_POLICY
from data.system_builder import get_planning_system
from heuristics.iterative import evaluate_five_portfolios
from models.lower_layer import (
    configure_test_hydro_unit,
    solve_lower_layer,
)
from models.upper_layer import solve_upper_layer


UPPER_SCENARIO = "Maior_Rampa"
LOWER_SCENARIOS = ("Maior_Rampa", "P50_Carga")
ALPHAS = (0.0, 0.3)
FLEX_MULTIPLIER_INIT = 1.5
FLEX_MULTIPLIER_STEP = 0.5
MAX_REPLAN_ITER = 10
LOFPO_TARGET = 0.1
STOP_SCENARIO = "P50_Carga"
STOP_ALPHA = 0.3

OUTPUT_FILE = (
    Path(__file__).resolve().parent
    / "outputs"
    / "upper_lower_scenario_comparison.csv"
)
PORTFOLIO_OUTPUT_FILE = (
    Path(__file__).resolve().parent
    / "outputs"
    / "five_portfolio_evaluation.csv"
)


def main():

    flex_multiplier = FLEX_MULTIPLIER_INIT

    for replan_iter in range(1, MAX_REPLAN_ITER + 1):

        print(f"\n{'#'*60}")
        print(f"# REPLANEJAMENTO {replan_iter}/{MAX_REPLAN_ITER} "
              f"| flex_multiplier = {flex_multiplier}")
        print(f"{'#'*60}")

        # ─────────────────────────────────────────────
        # UPPER LAYER
        # ─────────────────────────────────────────────
        upper_system = get_planning_system(
            load_scenario=UPPER_SCENARIO,
        )
        upper_result = solve_upper_layer(
            flex_multiplier,
            [],
            0,
            upper_system,
        )
        selected_ids = upper_result["selected_ids"]

        print(f"\n===== UPPER LAYER: {UPPER_SCENARIO} =====")
        print(f"Flex multiplier: {flex_multiplier}")
        print(f"Unidades selecionadas: {selected_ids}")
        print(f"Custo de investimento: {upper_result['investment_cost']}")

        # ─────────────────────────────────────────────
        # AVALIAÇÃO DOS 5 PORTFÓLIOS
        # ─────────────────────────────────────────────
        OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
        portfolio_system = get_planning_system(
            load_scenario=UPPER_SCENARIO,
        )
        configure_test_hydro_unit(portfolio_system)
        portfolio_system["DGer"]["alpha_up"] = 0.0
        portfolio_system["DGer"]["alpha_down"] = 0.0
        portfolio_history = evaluate_five_portfolios(
            policy=DEFAULT_POLICY,
            official_portfolio=selected_ids,
            number_of_portfolios=5,
            seed=42,
            represented_hours=8760.0,
            load_scenario=UPPER_SCENARIO,
            planning_system=portfolio_system,
        )
        portfolio_df = pd.DataFrame(portfolio_history)
        PORTFOLIO_OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
        portfolio_df.to_csv(
            PORTFOLIO_OUTPUT_FILE,
            index=False,
            sep=";",
            decimal=",",
            encoding="utf-8-sig",
        )
        print("\n===== AVALIAÇÃO DOS CINCO PORTFÓLIOS =====")
        print(portfolio_df.to_string(index=False))

        # ─────────────────────────────────────────────
        # SELECIONA O MAIS BARATO
        # ─────────────────────────────────────────────
        valid_portfolios = portfolio_df[
            portfolio_df["status"].isin(["optimal", "gaplimit"])
        ].copy()
        if valid_portfolios.empty:
            raise RuntimeError(
                "Nenhum dos cinco portfólios terminou com status "
                "'optimal' ou 'gaplimit'."
            )

        valid_portfolios["total_annual_million_reais"] = (
            valid_portfolios["z1_annual_million_reais"]
            + valid_portfolios["z2_annual_million_reais"]
        )
        best_portfolio = valid_portfolios.loc[
            valid_portfolios["total_annual_million_reais"].idxmin()
        ]
        selected_ids = str(best_portfolio["selected_ids"]).split("|")
        print(
            "\nPortfólio selecionado para os cenários e alphas:",
            selected_ids,
        )

        # ─────────────────────────────────────────────
        # LOWER LAYER: cenários × alphas
        # ─────────────────────────────────────────────
        rows = []
        stop_case_lofpo_up = None

        for scenario in LOWER_SCENARIOS:
            for alpha in ALPHAS:
                is_stop_case = (
                    scenario == STOP_SCENARIO and alpha == STOP_ALPHA
                )
                print(f"\n===== LOWER LAYER: {scenario} | alpha={alpha:g} =====")
                lower_system = get_planning_system(
                    load_scenario=scenario,
                )
                configure_test_hydro_unit(lower_system)
                lower_system["DGer"]["alpha_up"] = alpha
                lower_system["DGer"]["alpha_down"] = alpha

                (
                    _model,
                    objective,
                    _df_final,
                    status,
                    flex_metrics,
                    cost_dict,
                    loaded_scenario,
                ) = solve_lower_layer(
                    system=lower_system,
                    selected_ids=selected_ids,
                    policy=DEFAULT_POLICY,
                    total_points=None,
                    export_results=False,
                    scenario_name=f"{scenario}_alpha_{alpha:g}",
                )

                row = {
                    "replan_iter": replan_iter,
                    "flex_multiplier": flex_multiplier,
                    "upper_scenario": UPPER_SCENARIO,
                    "upper_investment_cost": upper_result["investment_cost"],
                    "portfolio_number": int(best_portfolio["portfolio_number"]),
                    "portfolio_type": best_portfolio["portfolio_type"],
                    "portfolio_z1_annual_million_reais": best_portfolio[
                        "z1_annual_million_reais"
                    ],
                    "portfolio_z2_annual_million_reais": best_portfolio[
                        "z2_annual_million_reais"
                    ],
                    "selected_ids": "|".join(selected_ids),
                    "scenario": loaded_scenario,
                    "alpha": alpha,
                    "status": status,
                    "objective": objective,
                    "stop_criterion_case": is_stop_case,
                    "stop_criterion_met": None,
                }
                if flex_metrics is not None:
                    for metric in (
                        "LOFPO_up_mean",
                        "LOFPO_down_mean",
                        "IRRE_up_rate",
                        "IRRE_down_rate",
                    ):
                        row[metric] = flex_metrics.get(metric)

                    if is_stop_case:
                        lofpo_up = flex_metrics.get("LOFPO_up_mean")
                        if lofpo_up is not None:
                            stop_case_lofpo_up = float(lofpo_up)
                            row["stop_criterion_met"] = (
                                stop_case_lofpo_up < LOFPO_TARGET
                            )

                if cost_dict is not None:
                    row["total_cost"] = cost_dict.get("pos-Custo total")

                rows.append(row)
                pd.DataFrame(rows).to_csv(
                    OUTPUT_FILE,
                    index=False,
                    sep=";",
                    decimal=",",
                    encoding="utf-8-sig",
                )
                print(f"Status: {status} | Objetivo: {objective}")
                if flex_metrics is not None:
                    print(
                        "LOFPO_up_mean:",
                        flex_metrics.get("LOFPO_up_mean"),
                        "| LOFPO_down_mean:",
                        flex_metrics.get("LOFPO_down_mean"),
                    )

        # ─────────────────────────────────────────────
        # TESTE DE ADEQUAÇÃO
        # ─────────────────────────────────────────────
        print(f"\n{'='*60}")
        print(
            f"LOFPO_up para {STOP_SCENARIO}, alpha={STOP_ALPHA:g}: "
            f"{stop_case_lofpo_up if stop_case_lofpo_up is not None else 'indisponível'}"
        )
        print(f"Critério: < {LOFPO_TARGET}")
        print(f"{'='*60}")

        if (
            stop_case_lofpo_up is not None
            and stop_case_lofpo_up < LOFPO_TARGET
        ):
            print(f"✅ ADEQUADO! Parando na iteração {replan_iter}.")
            break

        if stop_case_lofpo_up is None:
            print(
                f"⚠️ LOFPO_up não disponível para {STOP_SCENARIO}, "
                f"alpha={STOP_ALPHA:g}; não é possível confirmar o critério."
            )
        else:
            print(
                f"❌ LOFPO_up = {stop_case_lofpo_up:.4f} >= {LOFPO_TARGET} "
                f"— replanejando com flex_multiplier = "
                f"{flex_multiplier + FLEX_MULTIPLIER_STEP}"
            )
        flex_multiplier += FLEX_MULTIPLIER_STEP

    else:
        print(f"\n⚠️ Não convergiu em {MAX_REPLAN_ITER} iterações.")

    print(f"\nAvaliação dos cinco portfólios salva em: {PORTFOLIO_OUTPUT_FILE}")
    print(f"Resumo dos cenários/alphas salvo em: {OUTPUT_FILE}")


if __name__ == "__main__":
    main()