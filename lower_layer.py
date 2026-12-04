from math import ceil, floor
from typing import Any
import plotly.graph_objects as go
import pandas as pd
from pyscipopt import Model, quicksum
import sys
from pathlib import Path
from datetime import datetime
from uuid import uuid4

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

#from compute_PTDF import compute_PTDF

from models.compute_PTDF import compute_PTDF

from domain.hydro import _hydro_unit_params
from data.system_builder import get_planning_system
from outputs.results_builder import get_dict_result_Version3,auditoria_results
from metrics.flexibility import calcula_LOFPO
from metrics.costs import summarize_run_cost_ute_vert
from metrics.summaries import pick_indices
from outputs.plots import plot_balanco_energia, plot_hydro_status_by_ug
from config import (
    DEFAULT_HYDRO_FACTOR,
    DEFAULT_HYDRO_PROD,
    DEFAULT_NMAQ,
    DEFAULT_PMIN,
)


def _parse_ramp_curve(value):
    if pd.api.types.is_list_like(value) and not isinstance(value, str):
        values = value
    elif pd.isna(value):
        return []
    else:
        values = str(value).split(";")

    return [
        float(item.strip() if isinstance(item, str) else item)
        for item in values
        if not pd.isna(item) and (not isinstance(item, str) or item.strip())
    ]


def configure_test_hydro_unit(
    system: dict[str, Any],
    nmaq: int = DEFAULT_NMAQ,
    pmin: float = DEFAULT_PMIN,
) -> dict[str, Any]:
    if nmaq <= 0:
        raise ValueError("nmaq deve ser maior que zero.")
    if not 0.0 <= pmin <= 1.0:
        raise ValueError("pmin deve estar entre 0 e 1.")
    if not system.get("UHE"):
        raise ValueError("O sistema não contém uma UHE para configurar.")

    uhe = system["UHE"][0]
    hydro_scale = 1.5
    machine_pmax = DEFAULT_HYDRO_PROD * DEFAULT_HYDRO_FACTOR / nmaq
    machine_pmin = pmin * machine_pmax
    uhe.update({
        "Nmaq": nmaq,
        "PmaxMaq": hydro_scale * machine_pmax,
        "PminMaq": hydro_scale * machine_pmin,
        "QmaxMaq": hydro_scale * DEFAULT_HYDRO_FACTOR / nmaq,
        "QminMaq": hydro_scale * machine_pmin / DEFAULT_HYDRO_PROD,
        "TonUG": 1,
        "ToffUG": 1,
        "CHStart": 5,
        "PrevOnUG": [0] * nmaq,
    })
    return system




def solve_lower_layer(
    system,
    selected_ids,
    policy,
    total_points=None,
    export_results=False,
    scenario_name=None,
    ): 

    #solve_lower_layer(system, selected_ids,policy):
    # Importando o sistema
    if system is None:
        system = get_planning_system()
    
    system = {
            "UHE": system["UHE"],
            "UHE_AFL": system["UHE_AFL"],
            "UTE": [ute for ute in system["UTE"] if ute["id"] in selected_ids],
            "DBAR": system["DBAR"].to_dict(orient="records"),
            "DLIN": system["DLIN"].to_dict(orient="records"),
            "DGer": system["DGer"],
            "LOAD_DIST": system["LOAD_DIST"].to_dict(orient="records"),
            "GEN_BUSES": system["GEN_BUSES"],
            "WIND": system["WIND"],
            "load_scenario_name" : system["load_scenario_name"],
        }

    #total_points = len(system["DGer"]["Carga"])
    #total_points=24*2 # teste para 2 dias
    if total_points is None:
        total_points = len(system["DGer"]["Carga"])
    n_uhe = len(system["UHE"])
    n_ute = len(system["UTE"])

    # ==========================
    # REDE / PTDF
    # ==========================
    DBAR = system["DBAR"]
    
    DLIN = system["DLIN"]
    nb = len(DBAR)
    n_lines = len(DLIN)

    slack = next(i for i, b in enumerate(DBAR) if str(b.get("tipo", "")).lower() == "slack")
    lines = [(l["de"] - 1, l["para"] - 1, float(l["x"])) for l in DLIN]
    Fmax = [float(l.get("limite", 1e12)) for l in DLIN]
    PTDF = compute_PTDF(lines, nb, slack)

    

    # -----------------------------
    # Mapeamento de geradores por barra
    # -----------------------------
    hydro_bus_1b = int(system["UHE"][0].get("bus", 30))
    #gen_buses_1b = list(system.get("GEN_BUSES", [30, 31, 32, 33, 34, 35, 36, 37, 38, 39]))

    gen_buses_1b = (
        system["GEN_BUSES"]["bus"]
        .astype(int)
        .tolist()
    )

    gen_bus = {("UHE", 0): hydro_bus_1b - 1}
    for ute in range(n_ute):
        gen_bus[("UTE", ute)] = gen_buses_1b[ute % len(gen_buses_1b)] - 1

    # -----------------------------
    # LOAD_DIST normalização
    # -----------------------------
    #load_dist = system.get("LOAD_DIST", {0: 1.0})
    load_dist = {
        int(d["bus_index"]): float(d["share"])
        for d in system["LOAD_DIST"]
        }
    if isinstance(load_dist, list):
        if len(load_dist) == 1 and isinstance(load_dist[0], dict):
            load_dist = load_dist[0]
        else:
            raise TypeError(f"LOAD_DIST veio como lista inesperada: type={type(load_dist)} len={len(load_dist)}")
    if isinstance(load_dist, dict):
        load_dist = {int(k): float(v) for k, v in load_dist.items()}
    else:
        raise TypeError(f"LOAD_DIST deveria ser dict, veio: {type(load_dist)}")

    # -----------------------------
    # Eólica
    # -----------------------------
    #wind_cfg = system.get("WIND", {"buses": [], "shares": []})
    wind_cfg = {
            int(d["buses"]): float(d["shares"])
            for d in system["WIND"]
            }
    wind_buses_1b = list(wind_cfg.keys())
    wind_shares = list(wind_cfg.values())

    if wind_buses_1b and len(wind_shares) != len(wind_buses_1b):
        wind_shares = [1.0 / len(wind_buses_1b)] * len(wind_buses_1b)
    if wind_shares:
        s = sum(wind_shares)
        wind_shares = [x / s for x in wind_shares]

    wind_bus_set = set([b - 1 for b in wind_buses_1b])
    wind_share_by_bus = {(b - 1): wind_shares[i] for i, b in enumerate(wind_buses_1b)}

    def load_at_bus(b, t):
        frac = float(load_dist.get(b, 0.0))
        return frac * float(system["DGer"]["Carga"][t])

    def wind_available_at_bus(b, t):
        total = float(system["DGer"]["Carga"][t]) - float(system["DGer"]["Carga_liquida"][t])
        if total < 0:
            total = 0.0
        return float(wind_share_by_bus.get(b, 0.0)) * total

    # -----------------------------
    # Mapear usinas por barra
    # -----------------------------
    uhe_on_bus = {b: [] for b in range(nb)}
    ute_on_bus = {b: [] for b in range(nb)}
    for (etype, idx), b in gen_bus.items():
        if etype == "UHE":
            uhe_on_bus[b].append(idx)
        elif etype == "UTE":
            ute_on_bus[b].append(idx)

    # ==========================
    # MODELO
    # ==========================
    model = Model("Unit_Commitment_HydroUG")
    model.setIntParam("display/verblevel", 3)

    # Variáveis hidráulicas agregadas (reservatório)
    vf, vt, vv = {}, {}, {}

    # Variáveis hidráulicas por unidade geradora (UG)
    on_h, su_h, sd_h = {}, {}, {}
    q_ug, p_ug = {}, {}

    # Variáveis térmicas
    gt, ut, yt, wt = {}, {}, {}, {}

    # Déficit e corte eólico por barra
    deficit_b, curt_b = {}, {}

    # Injeções e fluxos
    P_inj, flow = {}, {}

    # NOVO: folgas de flexibilidade (UP/DOWN) em relação à meta
    s_up, s_down = {}, {}

    # Parâmetros por UHE
    hp = [_hydro_unit_params(system["UHE"][i]) for i in range(n_uhe)]

    # ==========================
    # 1) CRIAÇÃO DE VARIÁVEIS
    # ==========================
    for t in range(total_points):
        # Hidro por usina e por UG
        for uhe in range(n_uhe):
            u = system["UHE"][uhe]
            params = hp[uhe]
            nug = params["nug"]

            vf[(uhe, t)] = model.addVar(
                name=f"VF_UHE{uhe}_POINT{t}", vtype="C", lb=u["Vmin"], ub=u["Vmax"]
            )
            vt[(uhe, t)] = model.addVar(
                name=f"VT_UHE{uhe}_POINT{t}", vtype="C", lb=0, ub=u["Engol"]
            )
            vv[(uhe, t)] = model.addVar(name=f"VV_UHE{uhe}_POINT{t}", vtype="C", lb=0)

            for g in range(nug):
                on_h[(uhe, g, t)] = model.addVar(name=f"ON_UHE{uhe}_UG{g}_POINT{t}", vtype="B")
                su_h[(uhe, g, t)] = model.addVar(name=f"SU_UHE{uhe}_UG{g}_POINT{t}", vtype="B")
                sd_h[(uhe, g, t)] = model.addVar(name=f"SD_UHE{uhe}_UG{g}_POINT{t}", vtype="B")

                q_ug[(uhe, g, t)] = model.addVar(name=f"QT_UHE{uhe}_UG{g}_POINT{t}", vtype="C", lb=0)
                p_ug[(uhe, g, t)] = model.addVar(name=f"PH_UHE{uhe}_UG{g}_POINT{t}", vtype="C", lb=0)

        # Térmicas
        for ute in range(n_ute):
            gt[(ute, t)] = model.addVar(
                name=f"GT_UTE{ute}_POINT{t}", vtype="C", ub=system["UTE"][ute]["Capac"]
            )
            ut[(ute, t)] = model.addVar(name=f"UT_UTE{ute}_POINT{t}", vtype="B")
            wt[(ute, t)] = model.addVar(name=f"WT_UTE{ute}_POINT{t}", vtype="B")
            yt[(ute, t)] = model.addVar(name=f"YT_UTE{ute}_POINT{t}", vtype="B")

        # Variáveis por barra
        for b in range(nb):
            if float(load_dist.get(b, 0.0)) > 0:
                deficit_b[(b, t)] = model.addVar(name=f"DEFICIT_B{b}_T{t}", vtype="C", lb=0)
            else:
                deficit_b[(b, t)] = model.addVar(name=f"DEFICIT_B{b}_T{t}", vtype="C", lb=0, ub=0)

            curt_b[(b, t)] = model.addVar(
                name=f"CURT_B{b}_T{t}", vtype="C", lb=0, ub=0 if b not in wind_bus_set else None
            )

            P_inj[(b, t)] = model.addVar(name=f"P_inj_{b}_{t}", lb=-2000, ub=2000)

        # Fluxos
        for l in range(n_lines):
            flow[(l, t)] = model.addVar(name=f"flow_{l}_{t}", vtype="C", lb=-Fmax[l], ub=Fmax[l])

        # NOVO: folgas de meta de flexibilidade neste intervalo 
        s_up[(t)] = model.addVar(name=f"S_up_t{t}", vtype="C", lb=0.0)
        s_down[(t)] = model.addVar(name=f"S_down_t{t}", vtype="C", lb=0.0)

    # ==========================
    # 2) RESTRIÇÕES HIDRÁULICAS (reservatório + UCH por UG)
    # ==========================

    afl_uhe1 = [
    row["UHE1"]
    for row in system["UHE_AFL"]]

    for t in range(total_points):
        for uhe in range(n_uhe):
            u = system["UHE"][uhe]
            u["Afl"] = afl_uhe1
            params = hp[uhe]
            nug = params["nug"]

            # Balanço hídrico do reservatório (mantido)
            model.addCons(
                vf[(uhe, t)] + vt[(uhe, t)] + vv[(uhe, t)]
                == (vf[(uhe, t - 1)] if t > 0 else u["VI"]) + u["Afl"][t],
                name=f"Balanco_hidrico_{uhe}_{t}",
            )

            # Composição do turbinamento: VT = soma QT por UG (DESSEM-like 9.17.5)
            model.addCons(
                vt[(uhe, t)] == quicksum(q_ug[(uhe, g, t)] for g in range(nug)),
                name=f"ComposeVT_{uhe}_{t}",
            )

            # Limites e vínculo geração-turbinamento por UG (unidades idênticas; sem vazio)
            Qmin, Qmax = params["Qmin"], params["Qmax"]
            Pmin, Pmax = params["Pmin"], params["Pmax"]
            prod = params["prod"]
            

            for g in range(nug):
                # Enquanto ligada: Qmin*on <= q <= Qmax*on
                model.addCons(q_ug[(uhe, g, t)] <= Qmax * on_h[(uhe, g, t)], name=f"Qmax_{uhe}_{g}_{t}")
                model.addCons(q_ug[(uhe, g, t)] >= Qmin * on_h[(uhe, g, t)], name=f"Qmin_{uhe}_{g}_{t}")

                # Ligação linear (produtividade constante): p = Prod * q
                model.addCons(p_ug[(uhe, g, t)] == prod * q_ug[(uhe, g, t)], name=f"LinkPQ_{uhe}_{g}_{t}")

                # Limites redundantes de potência (ajudam numericamente)
                model.addCons(p_ug[(uhe, g, t)] <= Pmax * on_h[(uhe, g, t)], name=f"Pmax_{uhe}_{g}_{t}")
                model.addCons(p_ug[(uhe, g, t)] >= Pmin * on_h[(uhe, g, t)], name=f"Pmin_{uhe}_{g}_{t}")

                # Transição de estado (UC por UG)
                on_prev = params["PrevOnUG"][g] if t == 0 else on_h[(uhe, g, t - 1)]
                model.addCons(
                    on_h[(uhe, g, t)] - on_prev == su_h[(uhe, g, t)] - sd_h[(uhe, g, t)],
                    name=f"HydroState_{uhe}_{g}_{t}",
                )
                model.addCons(
                    su_h[(uhe, g, t)] + sd_h[(uhe, g, t)] <= 1,
                    name=f"HydroNoSimul_{uhe}_{g}_{t}",
                )

                # Mínimo tempo ligada/desligada por UG (formulação "backward" sem look-ahead)
                Ton, Toff = params["Ton"], params["Toff"]
                if Ton > 0 and t >= Ton - 1:
                    model.addCons(
                        quicksum(su_h[(uhe, g, k)] for k in range(t - Ton + 1, t + 1)) <= on_h[(uhe, g, t)],
                        name=f"HydroMinUp_{uhe}_{g}_{t}",
                    )
                if Toff > 0 and t >= Toff - 1:
                    model.addCons(
                        quicksum(sd_h[(uhe, g, k)] for k in range(t - Toff + 1, t + 1)) <= 1 - on_h[(uhe, g, t)],
                        name=f"HydroMinDown_{uhe}_{g}_{t}",
                    )


                 
            if policy == "compact":
                # política compacta: poucas UGs ligadas
                model.addCons(
                    quicksum(on_h[(0, g, t)] for g in range(hp[0]["nug"])) <= ceil(0.5 * hp[0]["nug"]),
                    name=f"CompactPolicy_t{t}"
                )
            elif policy == "dispersed":
                # política dispersa: muitas UGs ligadas
                model.addCons(
                    quicksum(on_h[(0, g, t)] for g in range(hp[0]["nug"])) >= floor(0.8 * hp[0]["nug"]),
                    name=f"DispersedPolicy_t{t}"
                )
            elif policy == "free":
                pass

    # ==========================
    # 3) RESTRIÇÕES TÉRMICAS (mantidas do seu modelo)
    # ==========================
    for ute in system["UTE"]:
        for col in ["TrUp", "TrDn"]:
            ute[col] = _parse_ramp_curve(ute[col])

    for t in range(total_points):
        for ute in range(n_ute):
            prev_ut = system["UTE"][ute]["PrevStatus"]
            prev_gt = system["UTE"][ute]["PrevGen"]
            initial_hours = system["UTE"][ute]["PrevHours"]

            u_prev = prev_ut if t == 0 else ut[(ute, t - 1)]
            g_prev = prev_gt if t == 0 else gt[(ute, t - 1)]

            model.addCons(
                ut[(ute, t)] - u_prev == yt[(ute, t)] - wt[(ute, t)],
                name=f"state_transition_{ute}_{t}",
            )
            model.addCons(yt[(ute, t)] + wt[(ute, t)] <= 1, name=f"Start_up_2_{ute}_{t}")

            t_on = system["UTE"][ute]["Ton"]
            t_off = system["UTE"][ute]["Toff"]

            if t == 0:
                if prev_ut == 1:
                    effective_ton = max(t_on - initial_hours, 0)
                    if effective_ton > 0:
                        model.addCons(
                            quicksum(ut[(ute, t + i)] for i in range(min(effective_ton, total_points - t)))
                            >= min(effective_ton, total_points - t),
                            name=f"T_on_{ute}_{t}",
                        )
                else:
                    effective_toff = max(t_off - initial_hours, 0)
                    if effective_toff > 0:
                        model.addCons(
                            quicksum((1 - ut[(ute, t + i)]) for i in range(min(effective_toff, total_points - t)))
                            >= min(effective_toff, total_points - t),
                            name=f"T_off_{ute}_{t}",
                        )
            else:
                model.addCons(
                    quicksum(ut[(ute, t + i)] if t + i < total_points else 0 for i in range(t_on))
                    >= min(t_on, total_points - t) * (ut[(ute, t)] - ut[(ute, t - 1)]),
                    name=f"T_on_{ute}_{t}",
                )
                model.addCons(
                    quicksum((1 - ut[(ute, t + i)]) if t + i < total_points else 0 for i in range(t_off))
                    >= min(t_off, total_points - t) * (ut[(ute, t - 1)] - ut[(ute, t)]),
                    name=f"T_off_{ute}_{t}",
                )

            M = system["UTE"][ute]["Capac"]
            Ramp_up = system["UTE"][ute]["RampUp"]
            Ramp_down = system["UTE"][ute]["RampDown"]
            TrUp = system["UTE"][ute]["TrUp"]

            model.addCons(
                gt[(ute, t)] - g_prev <= Ramp_up * u_prev + M * yt[(ute, t)],
                name=f"ramp_up_{ute}_{t}",
            )
            model.addCons(
                g_prev - gt[(ute, t)] <= Ramp_down * ut[(ute, t)] + M * wt[(ute, t)],
                name=f"ramp_down_{ute}_{t}",
            )
            model.addCons(
                gt[(ute, t)]
                >= quicksum(TrUp[k] * yt[(ute, t - k)] for k in range(len(TrUp)) if t - k >= 0),
                name=f"startup_traj_{ute}_{t}",
            )
            model.addCons(
                gt[(ute, t)] >= system["UTE"][ute]["Gmin"] * (ut[(ute, t)] - yt[(ute, t)]),
                name=f"gen_min_{ute}_{t}",
            )
            model.addCons(
                gt[(ute, t)] <= system["UTE"][ute]["Capac"] * ut[(ute, t)],
                name=f"gen_max_{ute}_{t}",
            )

    # ==========================
    # 4) CORTES EÓLICOS + INJEÇÕES + KCL
    # ==========================
    for t in range(total_points):
        for b in range(nb):
            if b in wind_bus_set:
                model.addCons(curt_b[(b, t)] <= wind_available_at_bus(b, t), name=f"curt_limit_{b}_{t}")

            # Geração na barra: hidro por UG (somatório) + térmica
            gen_uhe_b = 0
            if uhe_on_bus[b]:
                gen_uhe_b = quicksum(
                    quicksum(p_ug[(uhe, g, t)] for g in range(hp[uhe]["nug"]))
                    for uhe in uhe_on_bus[b]
                )

            gen_ute_b = quicksum(gt[(ute, t)] for ute in ute_on_bus[b]) if ute_on_bus[b] else 0

            model.addCons(
                P_inj[(b, t)]
                == gen_uhe_b
                + gen_ute_b
                - load_at_bus(b, t)
                + deficit_b[(b, t)]
                + wind_available_at_bus(b, t)
                - curt_b[(b, t)],
                name=f"NodeInjection_{b}_{t}",
            )

        model.addCons(quicksum(P_inj[(b, t)] for b in range(nb)) == 0, name=f"KCL_t{t}")

    # ==========================
    # 5) FLUXOS VIA PTDF
    # ==========================
    for t in range(total_points):
        for l in range(n_lines):
            model.addCons(
                flow[(l, t)] == quicksum(PTDF[l, b] * P_inj[(b, t)] for b in range(nb)),
                name=f"PTDF_flow_{l}_{t}",
            )


    # ==========================
    # 5b) RESTRIÇÕES DE FLEXIBILIDADE vs EÓLICA (NOVO)
    # ==========================
    alpha_up = system["DGer"].get("alpha_up", 0.0)
    alpha_down = system["DGer"].get("alpha_down", 0.0)

    f_up_ute = {}
    f_down_ute = {}

    for ute in range(n_ute):
        for t in range(total_points):
            f_up_ute[(ute, t)] = model.addVar(
                name=f"F_UP_UTE{ute}_T{t}", vtype="C", lb=0
            )
            f_down_ute[(ute, t)] = model.addVar(
                name=f"F_DOWN_UTE{ute}_T{t}", vtype="C", lb=0
            )

    for t in range(total_points):
        # Aproximação da flexibilidade UP/ DOWN disponível no período t

        # Parte térmica: RU/RD * unidade ligada
        for ute in range(n_ute):
            Pmax = system["UTE"][ute]["Capac"]
            Pmin = system["UTE"][ute]["Gmin"]
            RU = system["UTE"][ute]["RampUp"]
            RD = system["UTE"][ute]["RampDown"]

            # UP: limitada pela rampa e pelo headroom real
            model.addCons(
                f_up_ute[(ute, t)] <= RU,
                name=f"FUpRamp_UTE{ute}_T{t}"
            )
            model.addCons(
                f_up_ute[(ute, t)] <= Pmax * ut[(ute, t)] - gt[(ute, t)],
                name=f"FUpHead_UTE{ute}_T{t}"
            )
            model.addCons(
                f_up_ute[(ute, t)] <= RU * ut[(ute, t)],
                name=f"FUpOn_UTE{ute}_T{t}"
            )
            # DOWN: limitada pela rampa e pelo footroom real
            model.addCons(
                f_down_ute[(ute, t)] <= RD,
                name=f"FDownRamp_UTE{ute}_T{t}"
            )
            model.addCons(
                f_down_ute[(ute, t)] <= gt[(ute, t)] - Pmin * ut[(ute, t)],
                name=f"FDownFoot_UTE{ute}_T{t}"
            )
            model.addCons(
                f_down_ute[(ute, t)] <= RD * ut[(ute, t)],
                name=f"FDownOn_UTE{ute}_T{t}"
            )
        # Parte hidráulica: span (Pmax-Pmin) por UG ligada
        #F_up_uhe = quicksum(
        #    (hp[uhe]["Pmax"] - hp[uhe]["Pmin"]) *
        #    quicksum(on_h[(uhe, g, t)] for g in range(hp[uhe]["nug"]))
        #    for uhe in range(n_uhe)
        #)
        #F_down_uhe = F_up_uhe  # mesma aproximação para DOWN

        
        #F_up_t = F_up_ute + f_up_uhe
        #F_down_t = F_down_ute + f_down_uhe

        # Geração intermitente "disponível" no sistema (eólica implícita)
        gross_t = float(system["DGer"]["Carga"][t])
        net_t = float(system["DGer"]["Carga_liquida"][t])
        P_res_t = max(gross_t - net_t, 0.0)

        F_up_t = quicksum(
            f_up_ute[(ute, t)]
            for ute in range(n_ute)
        ) + quicksum(
            hp[uhe]["Pmax"] * on_h[(uhe, g, t)] - p_ug[(uhe, g, t)]
            for uhe in range(n_uhe)
            for g in range(hp[uhe]["nug"])
        )

        F_down_t = quicksum(
            f_down_ute[(ute, t)]
            for ute in range(n_ute)
        ) + quicksum(
            p_ug[(uhe, g, t)] - hp[uhe]["Pmin"] * on_h[(uhe, g, t)]
            for uhe in range(n_uhe)
            for g in range(hp[uhe]["nug"])
        )

        #ajuste beta
        #rup_series = system["DGer"].get(
        #    "Rup"
        #)
#
        #rdown_series = system["DGer"].get(
        #    "Rdown"
        #)
        ## Restrições com folga
#
        #if alpha_up > 0:
        #    model.addCons(
        #        F_up_t + s_up[(t)] >= alpha_up * max(rup_series[t+1] if rup_series is not None and len(rup_series) > t+1 else 0.0, 0.0),
        #        name=f"FlexUpTarget_t{t}",
        #    )
        #if alpha_down > 0:
        #    model.addCons(
        #        F_down_t + s_down[(t)] >= alpha_down * abs(rdown_series[t+1] if rdown_series is not None and len(rdown_series) > t+1 else 0.0),
        #        name=f"FlexDownTarget_t{t}",
        #    )        
        # Restrições com folga
        if alpha_up > 0:
            model.addCons(
                F_up_t + s_up[(t)] >= alpha_up * P_res_t,
                name=f"FlexUpTarget_t{t}",
            )
        if alpha_down > 0:
            model.addCons(
                F_down_t + s_down[(t)] >= alpha_down * P_res_t,
                name=f"FlexDownTarget_t{t}",
            )
    # ==========================
    # 6) OBJETIVO
    # ==========================
    ute_cost_total = quicksum(
        gt[(ute, t)] * system["UTE"][ute]["CVU"] for ute in range(n_ute) for t in range(total_points)
    )

    kk=1.0
    ute_start_cost = quicksum(system["UTE"][ute]["Cstart"] *kk* system["UTE"][ute]["Capac"] * yt[(ute,t)] for ute in range(n_ute) for t in range(total_points))

    vv_cost_total = quicksum(
        vv[(uhe, t)] * system["UHE"][uhe]["VertCost"] for uhe in range(n_uhe) for t in range(total_points)
    )
    deficit_cost_total = quicksum(
        deficit_b[(b, t)] * system["DGer"]["CDef"] for b in range(nb) for t in range(total_points)
    )
    curt_cost_total = quicksum(
        curt_b[(b, t)] * system["DGer"].get("Ccur", 1000) for b in range(nb) for t in range(total_points)
    )

    hydro_start_cost = quicksum(
        hp[uhe]["Cstart"] * hp[uhe]["Pmax"] * su_h[(uhe, g, t)]
        for uhe in range(n_uhe)
        for g in range(hp[uhe]["nug"])
        for t in range(total_points)
    )

    # NOVO: custo da falta de flexibilidade
    Cflex = system["DGer"].get("Cflex", 0.0)
    flex_shortfall_cost = Cflex * quicksum(
        s_up[(t)] + s_down[(t)] for t in range(total_points)
    )

    # no final do horizonte (t = total_points-1)
    model.addCons(vf[(0, total_points-1)] >= 0.98 * system["UHE"][0]["VI"], name="TerminalStorage")

    model.setObjective(
        ute_cost_total
        + ute_start_cost
        + vv_cost_total
        + deficit_cost_total
        + curt_cost_total
        + hydro_start_cost
        + flex_shortfall_cost,          # NOVO
        sense="minimize")
    # ==========================
    # OTIMIZA
    # ==========================
    model.setParam(
        "limits/time",
        180.0,
    )

    model.setParam(
        "limits/gap",
        0.001,
    )

    model.setParam(
        "display/verblevel",
        2,
    )

    model.optimize()




    if model.getStatus() == "optimal" or model.getStatus() == "timelimit" or model.getStatus() == "gaplimit":
        fob = model.getObjVal()
        print(f"\n✅ Resultado ótimo encontrado! FOB: {fob/1e6:.4f}")

        df_final = get_dict_result_Version3(system, model)
        rows = []

        # ==========================
        # Variáveis do SCIP
        # ==========================
        for v in model.getVars():

            rows.append({
                "type": "VAR",
                "name": v.name,
                "value": model.getVal(v)
            })

        # ==========================
        # Série de carga
        # ==========================
        for t in range(total_points):

            rows.append({
                "type": "INPUT",
                "name": f"CARGA_T{t}",
                "value": float(system["DGer"]["Carga"][t])
            })

        # ==========================
        # Série carga líquida
        # ==========================
        for t in range(total_points):

            rows.append({
                "type": "INPUT",
                "name": f"CARGA_LIQ_T{t}",
                "value": float(system["DGer"]["Carga_liquida"][t])
            })

        # ==========================
        # Renovável implícita
        # ==========================
        for t in range(total_points):

            wind_total = (
                float(system["DGer"]["Carga"][t])
                - float(system["DGer"]["Carga_liquida"][t])
            )

            rows.append({
                "type": "INPUT",
                "name": f"WIND_TOTAL_T{t}",
                "value": wind_total
            })

        df_vars = pd.DataFrame(rows)

        df_vars.to_excel(
            "all_variables.xlsx",
            index=False
        )

        auditoria_results(df_vars, [], [], [])
        indices_flex = calcula_LOFPO(
            df_final=df_final,
            system=system,
            delta_t=1.0,
            dt_hours=1.0,
            burn_in=6,
            n_periodos_avaliacao=total_points,
        )
        indices_flex["df_detail"].to_csv(f"df_flex_detail.csv", index=True, sep=';', decimal=',')
        if export_results:
            scenario_id = scenario_name or f"{policy}_lower_layer_test"
            df_final.to_csv(
                f"./Resultados/{scenario_id}_operacao.csv",
                index=True,
                sep=";",
                decimal=","
            )
            if indices_flex is not None and "df_detail" in indices_flex:
                indices_flex["df_detail"].to_csv(
                    f"./Resultados/{scenario_id}_flex_detail.csv",
                    index=True,
                    sep=";",
                    decimal=","
                )
            
        t_start = 6

        ute_cost_total_val = sum(
            model.getVal(gt[(ute, t)]) * system["UTE"][ute]["CVU"]
            for ute in range(n_ute)
            for t in range(t_start, total_points)
        )

        ute_start_cost_val = sum(
            system["UTE"][ute]["Cstart"] * system["UTE"][ute]["Capac"] * model.getVal(yt[(ute, t)])
            for ute in range(n_ute)
            for t in range(t_start, total_points)
        )

        vv_cost_total_val = sum(
            model.getVal(vv[(uhe, t)]) * system["UHE"][uhe]["VertCost"]
            for uhe in range(n_uhe)
            for t in range(t_start, total_points)
        )

        deficit_cost_total_val = sum(
            model.getVal(deficit_b[(b, t)]) * system["DGer"]["CDef"]
            for b in range(nb)
            for t in range(t_start, total_points)
        )

        curt_cost_total_val = sum(
            model.getVal(curt_b[(b, t)]) * system["DGer"].get("Ccur", 1000)
            for b in range(nb)
            for t in range(t_start, total_points)
        )

        hydro_start_cost_val = sum(
            hp[uhe]["Cstart"] * hp[uhe]["Pmax"] * model.getVal(su_h[(uhe, g, t)])
            for uhe in range(n_uhe)
            for g in range(hp[uhe]["nug"])
            for t in range(t_start, total_points)
        )

        flex_shortfall_cost_val = system["DGer"].get("Cflex", 0.0) * sum(
            model.getVal(s_up[(t)]) + model.getVal(s_down[(t)])
            for t in range(t_start, total_points)
        )

        
        custo_total_val = (
            ute_cost_total_val
            + ute_start_cost_val
            + vv_cost_total_val
            + deficit_cost_total_val
            + curt_cost_total_val
            + hydro_start_cost_val
            + flex_shortfall_cost_val
        )

        
        cost_dict = {
            "pos-Custo UTE_variavel_total": ute_cost_total_val,
            "pos-Custo UTE_start_total": ute_start_cost_val,
            "pos-Custo vert_total": vv_cost_total_val,
            "pos-Custo deficit_total": deficit_cost_total_val,
            "pos-Custo curt_total": curt_cost_total_val,
            "pos-Custo UHE_start_total": hydro_start_cost_val,
            "pos-Custo flex total": flex_shortfall_cost_val,
            "pos-Custo total": custo_total_val,
            "pos-fob": fob
        }

        fig=plot_balanco_energia(system,df_final,n_uhe,n_ute)
        fig.show()
        return model, fob, df_final, model.getStatus(), indices_flex,cost_dict,system["load_scenario_name"]

    print(" Deu pau na otimização!... não factível")
    return None, None, None, model.getStatus(), None, None,system["load_scenario_name"]


if __name__ == "__main__":

    policy = "free"
    Nmaq = 5
    scenarios_alpha = [0,0.3,0.5,0.7]
    LOWER_SCENARIOS = ("Maior_Rampa", "P50_Carga","P05_Carga","P95_Carga","Maior_Renovavel","Menor_Renovavel")
    #LOWER_SCENARIOS = ("Menor_Renovavel",)
    #scenarios_alpha = [0.8]
    pmin = 0.4
    
    for scenario in LOWER_SCENARIOS:
        for alpha in scenarios_alpha:   


            base_system = get_planning_system(
                load_scenario=scenario,
            )
            # carga media selected_ids = ["geramar_ajuste_oil", "coal_4", "gas_1", "gas_2", "oil_4"]

            #selected_ids=['coal_1', 'coal_3', 'gas_1', 'gas_2', 'geramar_ajuste_oil', 'oil_4']
            selected_ids=['geramar_ajuste_oil','coal_1','coal_4','gas_1','gas_2']
            configure_test_hydro_unit(
                base_system,
                nmaq=Nmaq,
                pmin=pmin,
            )
            base_system["DGer"]["alpha_up"] = alpha
            base_system["DGer"]["alpha_down"] = alpha

            model, fob, df_final, status, indices_flex, cost_dict,cenario_carga = solve_lower_layer(
                system=base_system,
                selected_ids=selected_ids,
                policy=policy,
                total_points=len(base_system["DGer"]["Carga"]),
                export_results=False,
                scenario_name="teste_lower_layer",
            )
            print("\n===== RESUMO DO TESTE =====")
            print("status:", status)
            print("fob:", fob)
            if indices_flex is not None:
                print("LOFPO_up_mean:", indices_flex.get("LOFPO_up_mean"))
                print("LOFPO_down_mean:", indices_flex.get("LOFPO_down_mean"))
                print("IRRE_up_rate:", indices_flex.get("IRRE_up_rate"))
                print("IRRE_down_rate:", indices_flex.get("IRRE_down_rate"))
            if cost_dict is not None:
                print("\nCustos pós-processados:")
                for k, v in cost_dict.items():
                    print(f"{k}: {v}")
            if df_final is not None:
                print("\nPrimeiras linhas do resultado:")
                print(df_final.head())

                resumo = {
                    "Politica": policy,
                    "Nmaq": Nmaq,
                    "Pmin": pmin,
                    "Alpha": alpha,
                }
                if indices_flex is not None:
                    resumo.update(pick_indices(indices_flex))
                resumo.update(summarize_run_cost_ute_vert(df_final, 1.0))
                if cost_dict is not None:
                    resumo.update(cost_dict)
                df_resumo = pd.DataFrame([resumo])


                # ==========================================================
                # IDENTIFICAÇÃO DA EXECUÇÃO
                # ==========================================================
                agora = datetime.now()
                id_execucao = uuid4().hex[:8]

                data_hora_execucao = agora.strftime(
                    "%Y-%m-%d %H:%M:%S"
                )


                # ==========================================================
                # ARQUIVOS DE SAÍDA
                # ==========================================================
                pasta_saida = Path("./outputs")

                pasta_saida.mkdir(
                    parents=True,
                    exist_ok=True,
                )

                arquivo_resumo = (
                    pasta_saida
                    / "teste_lower_layer_resumo.csv"
                )



                # ==========================================================
                # RESUMO DA EXECUÇÃO
                # Uma linha nova por execução
                # ==========================================================
                df_resumo_saida = df_resumo.copy()

                df_resumo_saida.insert(
                    0,
                    "id_execucao",
                    id_execucao,
                )

                df_resumo_saida.insert(
                    1,
                    "data_hora_execucao",
                    data_hora_execucao,
                )

                df_resumo_saida.insert(
                    1,
                    "cenario de carga",
                    cenario_carga,
                )
        
                

                df_resumo_saida.to_csv(
                    arquivo_resumo,
                    mode="a",
                    header=not arquivo_resumo.exists(),
                    index=False,
                    sep=";",
                    decimal=",",
                    encoding="utf-8-sig",
                )


                df_resumo.to_csv(
                    "teste_lower_layer_portfolio(2).csv",
                    index=False,
                    sep=";",
                    decimal=",",
                    encoding="utf-8-sig",
                )
                
                df_final.to_csv(
                    "teste_df_final_earm.csv",
                    index=False,
                    sep=";",
                    decimal=",",
                    encoding="utf-8-sig",
                )
                
                print(f"\nResumo salvo em teste_lower_layer_resumo{datetime.now().strftime('%H:%M:%S')}.csv")