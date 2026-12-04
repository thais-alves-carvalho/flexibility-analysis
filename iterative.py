# src/heuristics/iterative.py
from __future__ import annotations

import random
from typing import Any

from data.system_builder import get_planning_system
from models.lower_layer import solve_lower_layer


#OFFICIAL_PORTFOLIO = [
#    "geramar_ajuste_oil",
#    "coal_4",
#    "gas_1",
#    "gas_2",
#    "oil_4",
#]

#OFFICIAL_PORTFOLIO = ['geramar_ajuste_oil', 'coal_1', 'coal_3', 'coal_4', 'gas_1', 'gas_2']

def annuity(rate: float, life: int) -> float:
    """Fator de recuperação de capital."""

    rate = float(rate)
    life = int(life)

    if life <= 0:
        raise ValueError("A vida útil deve ser positiva.")

    if rate < 0:
        raise ValueError("A taxa de desconto não pode ser negativa.")

    if rate == 0:
        return 1.0 / life

    return (
        rate * (1.0 + rate) ** life
        / ((1.0 + rate) ** life - 1.0)
    )


def calculate_z1(
    system: dict,
    selected_ids: list[str],
) -> float:
    """
    Calcula o custo anualizado de investimento do portfólio.

    Retorno:
        Z1 em milhões de reais por ano.
    """

    ute_data = system["UTE"]

    # Caso system["UTE"] seja um dicionário indexado pelo ID da UTE
    if isinstance(ute_data, dict) and all(
        isinstance(value, dict)
        for value in ute_data.values()
    ):
        ute_by_id = ute_data

    # Caso system["UTE"] seja uma lista de dicionários
    elif isinstance(ute_data, list):
        ute_by_id = {
            str(ute.get("id", ute.get("ID"))): ute
            for ute in ute_data
        }

    # Caso system["UTE"] seja um DataFrame
    elif hasattr(ute_data, "iterrows"):
        id_column = "id" if "id" in ute_data.columns else "ID"

        ute_by_id = {
            str(row[id_column]): row.to_dict()
            for _, row in ute_data.iterrows()
        }

    else:
        raise TypeError(
            "Estrutura não reconhecida para system['UTE']."
        )

    z1 = 0.0

    for ute_id in selected_ids:
        ute_id = str(ute_id)

        if ute_id not in ute_by_id:
            raise KeyError(
                f"A UTE '{ute_id}' não foi encontrada em system['UTE']."
            )

        ute = ute_by_id[ute_id]

        investment_cost = float(ute["Custo"])
        discount_rate = float(ute["v"])
        useful_life = int(ute["life"])
        installed_power = float(ute["Capac"])

        annual_cost_per_mw = (
            investment_cost
            * annuity(discount_rate, useful_life)
        )

        annual_unit_cost = (
            annual_cost_per_mw
            * installed_power
        )

        z1 += annual_unit_cost

    return z1

def _get_ute_ids(system: dict[str, Any]) -> list[str]:
    """Return all UTE identifiers available in the planning system."""
    ute_data = system.get("UTE")
    if ute_data is None:
        raise KeyError("system does not contain the key 'UTE'.")

    if isinstance(ute_data, dict):
        # Supports either {id: parameters} or a dict of columns.
        if all(isinstance(value, dict) for value in ute_data.values()):
            ids = list(ute_data.keys())
        elif "id" in ute_data:
            ids = list(ute_data["id"])
        elif "ID" in ute_data:
            ids = list(ute_data["ID"])
        else:
            raise KeyError(
                "Could not identify UTE IDs. Expected a dictionary indexed "
                "by ID or a column named 'id'/'ID'."
            )
    else:
        # Supports list[dict] and DataFrame-like objects.
        try:
            if hasattr(ute_data, "columns"):
                id_column = "id" if "id" in ute_data.columns else "ID"
                ids = ute_data[id_column].tolist()
            else:
                ids = [item.get("id", item.get("ID")) for item in ute_data]
        except Exception as exc:
            raise TypeError("Unsupported structure for system['UTE'].") from exc

    ids = [str(item) for item in ids if item is not None]
    if not ids:
        raise ValueError("No UTE candidate IDs were found in system['UTE'].")
    return sorted(set(ids))


def generate_random_portfolios(
    available_ids: list[str],
    official_portfolio: list[str],
    number_of_portfolios: int = 5,
    seed: int = 42,
) -> list[list[str]]:
    """Create one official portfolio and unique random portfolios of equal size."""
    if number_of_portfolios < 1:
        raise ValueError("number_of_portfolios must be at least 1.")

    official = tuple(sorted(set(official_portfolio)))
    if len(official) != len(official_portfolio):
        raise ValueError("The official portfolio contains duplicated IDs.")

    missing = sorted(set(official).difference(available_ids))
    if missing:
        raise ValueError(
            "The following official portfolio IDs are absent from the system: "
            f"{missing}"
        )

    portfolio_size = len(official)
    if len(available_ids) < portfolio_size:
        raise ValueError(
            f"Only {len(available_ids)} UTEs are available, but each portfolio "
            f"requires {portfolio_size}."
        )

    rng = random.Random(seed)
    portfolios = {official}

    # Prevent an endless loop if very few combinations exist.
    max_attempts = 10_000
    attempts = 0
    while len(portfolios) < number_of_portfolios and attempts < max_attempts:
        candidate = tuple(sorted(rng.sample(available_ids, portfolio_size)))
        portfolios.add(candidate)
        attempts += 1

    if len(portfolios) < number_of_portfolios:
        raise RuntimeError(
            f"It was only possible to generate {len(portfolios)} unique "
            f"portfolios after {max_attempts} attempts."
        )

    # Keep the official case first and random cases afterwards.
    random_portfolios = sorted(p for p in portfolios if p != official)
    return [list(official)] + [list(p) for p in random_portfolios]


def annualize_z2(
    z2_window_reais: float,
    simulated_hours: int,
    represented_hours: float = 8760.0,
) -> float:
    """Convert the window cost in R$ to annual cost in million R$/year."""
    if simulated_hours <= 0:
        raise ValueError("simulated_hours must be positive.")
    if represented_hours <= 0:
        raise ValueError("represented_hours must be positive.")

    return (
        float(z2_window_reais)
        * float(represented_hours)
        / float(simulated_hours)
        / 1_000_000.0
    )


def _read_metric(result: dict[str, Any], *names: str) -> float | None:
    """Read the first available metric name without failing on naming variants."""
    for name in names:
        if name in result and result[name] is not None:
            return float(result[name])
    return None


def evaluate_five_portfolios(
    policy: str = "free",
    official_portfolio: list[str] | None = None,
    number_of_portfolios: int = 5,
    seed: int = 42,
    represented_hours: float = 8760.0,
    load_scenario: str | None = None,
    planning_system: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Evaluate one official and four random portfolios in the lower layer.

    Args:
        load_scenario: Optional load-sheet name to use for every portfolio.
        planning_system: Optional prepared system shared by all portfolio runs.

    The function stores, for every portfolio:
      - Z2 in the simulated window, in R$;
      - annualized Z2, in million R$/year;
      - LOFPO up/down;
      - IRRE up/down;
      - lower-layer cost breakdown.
    """
    if planning_system is None:
        system = get_planning_system(load_scenario=load_scenario)
    else:
        system = planning_system
        if (
            load_scenario is not None
            and system.get("load_scenario_name") != load_scenario
        ):
            raise ValueError(
                "planning_system does not match the requested load_scenario: "
                f"{system.get('load_scenario_name')!r} != {load_scenario!r}."
            )
    official = official_portfolio 
    available_ids = _get_ute_ids(system)

    portfolios = generate_random_portfolios(
        available_ids=available_ids,
        official_portfolio=official,
        number_of_portfolios=number_of_portfolios,
        seed=seed,
    )

    official_key = tuple(sorted(official))
    history: list[dict[str, Any]] = []

    for portfolio_number, selected_ids in enumerate(portfolios, start=1):
        portfolio_key = tuple(sorted(selected_ids))
        portfolio_type = (
            "oficial" if portfolio_key == official_key else "aleatorio"
        )

        print(
            f"\nPORTFOLIO {portfolio_number}/{len(portfolios)} "
            f"[{portfolio_type}]: {selected_ids}"
        )

        z1_annual = calculate_z1(
            system=system,
            selected_ids=selected_ids,
        )        
        lower_result = solve_lower_layer(
            system=system,
            selected_ids=selected_ids,
            policy=policy,
            total_points=None,
            export_results=False,
            scenario_name=None,
        )

        if not isinstance(lower_result, tuple) or len(lower_result) != 7:
            raise ValueError(
                "solve_lower_layer must return seven elements: model, z2, "
                "df_final, status, flex_result, cost_dict and scenario."
            )

        (
            model,
            z2_window,
            df_final,
            status,
            flex_result,
            cost_dict,
            scenario,
        ) = lower_result

        row: dict[str, Any] = {
            "portfolio_number": portfolio_number,
            "portfolio_type": portfolio_type,
            "selected_ids": "|".join(selected_ids),
            "status": status,
            "scenario": scenario,
            "z1_annual_million_reais": z1_annual,
            "alpha_up": system["DGer"].get("alpha_up", 0.0),
            "alpha_down": system["DGer"].get("alpha_down", 0.0),

        }

        if status != "optimal" and status != "gaplimit" :
            row.update(
                {
                    "simulated_hours": None,
                    "z2_window_reais": None,
                    "z2_annual_million_reais": None,
                    "LOFPO_up": None,
                    "LOFPO_down": None,
                    "IRRE_up": None,
                    "IRRE_down": None,
                }
            )
            history.append(row)
            print(f"Lower layer status: {status}")
            continue

        if df_final is None:
            raise RuntimeError(
                f"Lower layer status was {status!r}, but returned no results "
                f"for portfolio {selected_ids}."
            )
        if cost_dict is None:
            raise RuntimeError(
                f"Lower layer status was {status!r}, but returned no cost "
                f"breakdown for portfolio {selected_ids}."
            )
        if flex_result is None:
            raise RuntimeError(
                f"Lower layer status was {status!r}, but returned no "
                f"flexibility metrics for portfolio {selected_ids}."
            )

        z2_window = float(cost_dict["pos-Custo total"])
        simulated_hours = len(df_final)
        z2_annual = annualize_z2(
            z2_window_reais=float(z2_window),
            simulated_hours=simulated_hours,
            represented_hours=represented_hours,
        )

        row.update(
            {
                "simulated_hours": simulated_hours,
                "represented_hours": represented_hours,
                "z2_window_reais": float(z2_window),
                "z2_annual_million_reais": z2_annual,
                "LOFPO_up": _read_metric(
                    flex_result,
                    "LOFPO_up_mean",
                    "LOFPO_up",
                ),
                "LOFPO_down": _read_metric(
                    flex_result,
                    "LOFPO_down_mean",
                    "LOFPO_down",
                ),
                "IRRE_up": _read_metric(
                    flex_result,
                    "IRRE_up_rate",
                    "IRRE_up",
                ),
                "IRRE_down": _read_metric(
                    flex_result,
                    "IRRE_down_rate",
                    "IRRE_down",
                ),
                **cost_dict,
            }
        )
        history.append(row)

        print(f"Z2 window: R$ {float(z2_window):,.2f}")
        print(f"Z2 annual: R$ million {z2_annual:,.4f}/year")
        print(
            "LOFPO up/down: "
            f"{row['LOFPO_up']} / {row['LOFPO_down']}"
        )
        print(
            "IRRE up/down: "
            f"{row['IRRE_up']} / {row['IRRE_down']}"
        )

    return history


# Backward-compatible name for the current main.py, if desired.
def retro_candidates_loop(
    lofpo_target: float | None = None,
    max_iter: int = 5,
    policy: str = "free",
):
    del lofpo_target  # This simplified experiment does not use a stopping target.
    return evaluate_five_portfolios(
        policy=policy,
        number_of_portfolios=5,
        seed=42,
        represented_hours=8760.0,
    )

if __name__ == "__main__":
    results = retro_candidates_loop(
        lofpo_target=None,
        max_iter=5,
        policy="free",
    )
    print("\nFinal results:")
    for row in results:
        print(row)