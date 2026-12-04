import re
import pandas as pd
import numpy as np
from math import ceil, floor
import plotly.graph_objects as go
from pyscipopt import Model, quicksum
import sys
from pathlib import Path

def auditoria_results(df_vars, df_final=None, system=None, model=None, output_file="Auditoria_Resultados.xlsx"):
    """Gera auditoria horaria da solucao a partir do DataFrame de variaveis.

    Espera um DataFrame com, no minimo, as colunas ``name`` e ``value``.
    Tambem aceita o formato antigo em que as duas primeiras colunas representam
    o nome e o valor da variavel.
    """
    # ==========================================================
    # LEITURA E VALIDACAO
    # ==========================================================
    if df_vars is None or not isinstance(df_vars, pd.DataFrame) or df_vars.empty:
        raise ValueError(
            "df_vars esta vazio. A auditoria precisa receber o DataFrame "
            "gerado apos a otimizacao."
        )

    df = df_vars.copy()
    df.columns = [str(c).strip() for c in df.columns]

    if {"name", "value"}.issubset(df.columns):
        COL_VAR = "name"
        COL_VAL = "value"
    elif len(df.columns) >= 2:
        COL_VAR = df.columns[0]
        COL_VAL = df.columns[1]
    else:
        raise ValueError(
            "df_vars precisa possuir as colunas 'name' e 'value' "
            "ou, no minimo, duas colunas."
        )

    df[COL_VAR] = df[COL_VAR].astype(str).str.strip()
    df[COL_VAL] = pd.to_numeric(df[COL_VAL], errors="coerce")
    if df[COL_VAL].isna().any():
        exemplos = df.loc[df[COL_VAL].isna(), COL_VAR].head(10).tolist()
        raise ValueError(f"Ha valores nao numericos em '{COL_VAL}'. Exemplos: {exemplos}")

    # ==========================================================
    # IDENTIFICAR HORIZONTE
    # ==========================================================
    horas = set()
    for nome in df[COL_VAR]:
        for padrao in (r"_T(\d+)$", r"POINT(\d+)$", r"_t(\d+)$", r"_(\d+)$"):
            m = re.search(padrao, nome)
            if m:
                horas.add(int(m.group(1)))
                break

    horas = sorted(horas)
    if not horas:
        raise ValueError("Nenhum periodo horario foi identificado nos nomes das variaveis.")

    print(f"Horas encontradas: {len(horas)}")

    # ==========================================================
    # FUNCOES AUXILIARES
    # ==========================================================
    def soma_regex(regex, grupo_tempo=1):
        dados = {}
        padrao = re.compile(regex)
        for nome, valor in zip(df[COL_VAR], df[COL_VAL]):
            m = padrao.fullmatch(nome)
            if m:
                t = int(m.group(grupo_tempo))
                dados[t] = dados.get(t, 0.0) + float(valor)
        return dados

    def serie_obrigatoria(dados, rotulo):
        ausentes = [t for t in horas if t not in dados]
        if ausentes:
            raise ValueError(
                f"Nao foram encontrados valores de {rotulo} para as horas: {ausentes[:20]}"
                + ("..." if len(ausentes) > 20 else "")
            )
        return pd.Series([dados[t] for t in horas], index=horas, dtype=float)

    # ==========================================================
    # SERIES DE ENTRADA E RESULTADOS
    # ==========================================================
    carga = soma_regex(r"CARGA_T(\d+)")
    carga_liquida = soma_regex(r"CARGA_LIQ_T(\d+)")
    wind_total_input = soma_regex(r"WIND_TOTAL_T(\d+)")

    hydro = soma_regex(r"PH_UHE\d+_UG\d+_POINT(\d+)")
    thermal = soma_regex(r"GT_UTE\d+_POINT(\d+)")
    curtailment = soma_regex(r"CURT_B\d+_T(\d+)")
    deficit = soma_regex(r"DEFICIT_B\d+_T(\d+)")
    res_up = soma_regex(r"S_up_t(\d+)")
    res_down = soma_regex(r"S_down_t(\d+)")

    # ==========================================================
    # BALANCO ENERGETICO
    # ==========================================================
    audit = pd.DataFrame({"Hora": horas})
    audit["Carga"] = serie_obrigatoria(carga, "carga").to_numpy()
    audit["Carga_Liquida"] = serie_obrigatoria(
        carga_liquida, "carga liquida"
    ).to_numpy()

    audit["Geracao_Hidro"] = audit["Hora"].map(lambda t: hydro.get(t, 0.0))
    audit["Geracao_Termica"] = audit["Hora"].map(lambda t: thermal.get(t, 0.0))
    audit["Curtailment"] = audit["Hora"].map(lambda t: curtailment.get(t, 0.0))
    audit["Deficit"] = audit["Hora"].map(lambda t: deficit.get(t, 0.0))
    audit["Reserva_UP"] = audit["Hora"].map(lambda t: res_up.get(t, 0.0))
    audit["Reserva_DOWN"] = audit["Hora"].map(lambda t: res_down.get(t, 0.0))

    wind_calculada = (audit["Carga"] - audit["Carga_Liquida"]).clip(lower=0.0)
    if wind_total_input:
        wind_input = audit["Hora"].map(lambda t: wind_total_input.get(t, np.nan))
        if wind_input.isna().any():
            faltantes = audit.loc[wind_input.isna(), "Hora"].tolist()
            raise ValueError(f"WIND_TOTAL nao encontrado para as horas: {faltantes}")
        audit["Wind_Disponivel"] = wind_input.astype(float)
        audit["Diferenca_Wind_Input"] = audit["Wind_Disponivel"] - wind_calculada
    else:
        audit["Wind_Disponivel"] = wind_calculada
        audit["Diferenca_Wind_Input"] = 0.0

    audit["Wind_Usada"] = (
        audit["Wind_Disponivel"] - audit["Curtailment"]
    ).clip(lower=0.0)
    audit["Balanco_Check"] = (
        audit["Geracao_Hidro"]
        + audit["Geracao_Termica"]
        + audit["Wind_Usada"]
        + audit["Deficit"]
        - audit["Carga"]
    )
    audit["Balanco_OK"] = np.isclose(audit["Balanco_Check"], 0.0, atol=1e-6)

    # ==========================================================
    # DESPACHO POR UTE
    # ==========================================================
    ute_pattern = re.compile(r"GT_UTE(\d+)_POINT(\d+)")
    utes = sorted({int(m.group(1)) for nome in df[COL_VAR] if (m := ute_pattern.fullmatch(nome))})
    ute_rows = []
    for t in horas:
        row = {"Hora": t}
        for ute in utes:
            nome = f"GT_UTE{ute}_POINT{t}"
            valores = df.loc[df[COL_VAR].eq(nome), COL_VAL]
            row[f"UTE_{ute}"] = float(valores.sum()) if not valores.empty else 0.0
        ute_rows.append(row)
    df_ute = pd.DataFrame(ute_rows)

    # ==========================================================
    # CURTAILMENT POR BARRA
    # ==========================================================
    curt_bus = []
    curt_pattern = re.compile(r"CURT_B(\d+)_T(\d+)")
    for nome, valor in zip(df[COL_VAR], df[COL_VAL]):
        m = curt_pattern.fullmatch(nome)
        if m:
            curt_bus.append({
                "Barra": int(m.group(1)),
                "Hora": int(m.group(2)),
                "Curtailment": float(valor),
            })

    df_curt = pd.DataFrame(curt_bus, columns=["Barra", "Hora", "Curtailment"])
    if df_curt.empty:
        df_curt_resumo = pd.DataFrame(columns=["Barra", "Curtailment"])
    else:
        df_curt_resumo = (
            df_curt.groupby("Barra", as_index=False)["Curtailment"]
            .sum()
            .sort_values("Curtailment", ascending=False)
        )

    # ==========================================================
    # FLUXOS
    # ==========================================================
    flow_rows = []
    flow_pattern = re.compile(r"flow_(\d+)_(\d+)")
    for nome, valor in zip(df[COL_VAR], df[COL_VAL]):
        m = flow_pattern.fullmatch(nome)
        if m:
            flow_rows.append({
                "Linha": int(m.group(1)),
                "Hora": int(m.group(2)),
                "Fluxo": float(valor),
            })
    df_flow = pd.DataFrame(flow_rows, columns=["Linha", "Hora", "Fluxo"])

    # ==========================================================
    # RESUMO E EXPORTACAO
    # ==========================================================
    print("\n========== AUDITORIA ==========")
    print("Carga total:", audit["Carga"].sum())
    print("Geracao Hidraulica Total:", audit["Geracao_Hidro"].sum())
    print("Geracao Termica Total:", audit["Geracao_Termica"].sum())
    print("Eolica usada total:", audit["Wind_Usada"].sum())
    print("Curtailment Total:", audit["Curtailment"].sum())
    print("Deficit Total:", audit["Deficit"].sum())
    print("Reserva UP Media:", audit["Reserva_UP"].mean())
    print("Reserva DOWN Media:", audit["Reserva_DOWN"].mean())
    print("Maior erro absoluto de balanco:", audit["Balanco_Check"].abs().max())
    print("\nTOP 10 BARRAS COM MAIOR CURTAILMENT")
    print(df_curt_resumo.head(10))

    with pd.ExcelWriter(output_file, engine="openpyxl") as writer:
        audit.to_excel(writer, sheet_name="Balanco", index=False)
        df_ute.to_excel(writer, sheet_name="UTEs", index=False)
        df_curt.to_excel(writer, sheet_name="Curt_Barra_Hora", index=False)
        df_curt_resumo.to_excel(writer, sheet_name="Curt_Resumo", index=False)
        if not df_flow.empty:
            df_flow.to_excel(writer, sheet_name="Fluxos", index=False)

    print(f"\nArquivo gerado: {output_file}")

    fig = go.Figure([
        go.Scatter(x=audit["Hora"], y=audit["Geracao_Hidro"], stackgroup="one", name="Hidro"),
        go.Scatter(x=audit["Hora"], y=audit["Geracao_Termica"], stackgroup="one", name="Termica"),
        go.Scatter(x=audit["Hora"], y=audit["Wind_Usada"], stackgroup="one", name="Eolica"),
        go.Scatter(x=audit["Hora"], y=audit["Deficit"], stackgroup="one", name="Deficit"),
        go.Scatter(
            x=audit["Hora"],
            y=audit["Carga"],
            name="Carga",
            line=dict(color="black", width=3),
        ),
    ])
    fig.update_layout(
        title="Balanco energetico horario",
        xaxis_title="Hora",
        yaxis_title="Potencia / energia do intervalo",
        hovermode="x unified",
    )

    return audit, df_ute, df_curt, df_curt_resumo, df_flow, fig

def get_dict_result_Version3(system, model):


    total_points = len(system["DGer"]["Carga"])
    n_uhe = len(system["UHE"])
    n_ute = len(system["UTE"])
    nb = len(system["DBAR"])

    results_dict = {t: {} for t in range(total_points)}

    deficit_bus = {(b, t): 0.0 for b in range(nb) for t in range(total_points)}
    curt_bus = {(b, t): 0.0 for b in range(nb) for t in range(total_points)}
    s_up = {t: 0.0 for t in range(total_points)}
    s_down = {t: 0.0 for t in range(total_points)}

    for v in model.getVars():
        name = v.name
        value = model.getVal(v)

        m_ug = re.match(r"(PH|QT)_UHE(\d+)_UG(\d+)_POINT(\d+)", name)
        if m_ug:
            tipo, uhe_id, ug_id, t_str = m_ug.groups()
            t = int(t_str)
            uhe_id = int(uhe_id)
            ug_id = int(ug_id)

            if tipo == "PH":
                results_dict[t][f"Geracao UHE {uhe_id+1} UG {ug_id+1}"] = round(value, 8)
            else:
                results_dict[t][f"Turbinamento UHE {uhe_id+1} UG {ug_id+1}"] = round(value, 8)
            continue

        m_ug_st = re.match(r"(ON|SU|SD)_UHE(\d+)_UG(\d+)_POINT(\d+)", name)
        if m_ug_st:
            tipo, uhe_id, ug_id, t_str = m_ug_st.groups()
            t = int(t_str)
            uhe_id = int(uhe_id)
            ug_id = int(ug_id)

            label = {"ON": "Ligada", "SU": "Start", "SD": "Stop"}[tipo]
            results_dict[t][f"{label} UHE {uhe_id+1} UG {ug_id+1}"] = round(value, 0)
            continue

        match_uhe = re.match(r"(VF|VT|VV)_UHE(\d+)_POINT(\d+)", name)
        if match_uhe:
            tipo, uhe_id, t = match_uhe.groups()
            t = int(t)
            uhe_id = int(uhe_id)

            if tipo == "VF":
                results_dict[t][f"Vol final UHE {uhe_id+1}"] = round(value, 8)
            elif tipo == "VT":
                results_dict[t][f"Vol turbinado UHE {uhe_id+1}"] = round(value, 8)
            elif tipo == "VV":
                results_dict[t][f"Vol vertido UHE {uhe_id+1}"] = round(value, 8)
            continue

        match_ute = re.match(r"(GT|UT|WT|YT)_UTE(\d+)_POINT(\d+)", name)
        if match_ute:
            tipo, ute_id, t = match_ute.groups()
            t = int(t)
            ute_id = int(ute_id)

            if tipo == "GT":
                results_dict[t][f"Geracao UTE {ute_id+1}"] = round(value, 8)
            elif tipo == "UT":
                results_dict[t][f"Ligado UTE {ute_id+1}"] = round(value, 0)
            elif tipo == "YT":
                results_dict[t][f"Acionamento UTE {ute_id+1}"] = round(value, 0)
            elif tipo == "WT":
                results_dict[t][f"Desacionamento UTE {ute_id+1}"] = round(value, 0)
            continue

        match_def_b = re.match(r"DEFICIT_B(\d+)_T(\d+)", name)
        if match_def_b:
            b = int(match_def_b.group(1))
            t = int(match_def_b.group(2))
            deficit_bus[(b, t)] = float(value)
            results_dict[t][f"Deficit B{b+1}"] = round(value, 8)
            continue

        match_curt = re.match(r"CURT_B(\d+)_T(\d+)", name)
        if match_curt:
            b = int(match_curt.group(1))
            t = int(match_curt.group(2))
            curt_bus[(b, t)] = float(value)
            results_dict[t][f"Curt B{b+1}"] = round(value, 8)
            continue

        match_sup = re.match(r"S_up_t(\d+)", name)
        if match_sup:
            t = int(match_sup.group(1))
            s_up[t] = float(value)
            results_dict[t]["Slack Flex Up"] = round(value, 8)
            continue

        match_sdown = re.match(r"S_down_t(\d+)", name)
        if match_sdown:
            t = int(match_sdown.group(1))
            s_down[t] = float(value)
            results_dict[t]["Slack Flex Down"] = round(value, 8)
            continue

    for t in range(total_points):
        for b in range(nb):
            results_dict[t].setdefault(f"Deficit B{b+1}", round(deficit_bus[(b, t)], 8))
            results_dict[t].setdefault(f"Curt B{b+1}", round(curt_bus[(b, t)], 8))

        geracao_hidro_total_t = 0.0
        custo_vert_total_t = 0.0
        custo_start_hidro_total_t = 0.0

        for uhe_id in range(n_uhe):
            nug = int(system["UHE"][uhe_id].get("Nmaq", 0))

            gen_uhe = 0.0
            qt_uhe = 0.0
            start_uhe = 0.0

            for g in range(nug):
                gen_uhe += float(results_dict[t].get(f"Geracao UHE {uhe_id+1} UG {g+1}", 0.0))
                qt_uhe += float(results_dict[t].get(f"Turbinamento UHE {uhe_id+1} UG {g+1}", 0.0))
                start_uhe += float(results_dict[t].get(f"Start UHE {uhe_id+1} UG {g+1}", 0.0))

            if gen_uhe > 0.0 or qt_uhe > 0.0:
                results_dict[t][f"Geracao UHE {uhe_id+1}"] = round(gen_uhe, 8)
                results_dict[t][f"Vol turbinado UHE {uhe_id+1}"] = round(qt_uhe, 8)
            else:
                vt_value = float(results_dict[t].get(f"Vol turbinado UHE {uhe_id+1}", 0.0))
                prod = float(system["UHE"][uhe_id].get("Prod", 0.0))
                results_dict[t][f"Geracao UHE {uhe_id+1}"] = round(vt_value * prod, 8)

            vv_value = float(results_dict[t].get(f"Vol vertido UHE {uhe_id+1}", 0.0))
            c_vert = vv_value * float(system["UHE"][uhe_id].get("VertCost", 0.0))
            c_start_h = start_uhe * float(system["UHE"][uhe_id].get("CHStart", 0.0))

            results_dict[t][f"Custo vertimento UHE {uhe_id+1}"] = round(c_vert, 8)
            results_dict[t][f"Custo start UHE {uhe_id+1}"] = round(c_start_h, 8)

            geracao_hidro_total_t += float(results_dict[t].get(f"Geracao UHE {uhe_id+1}", 0.0))
            custo_vert_total_t += c_vert
            custo_start_hidro_total_t += c_start_h

        geracao_ute_total_t = 0.0
        custo_var_ute_total_t = 0.0
        custo_start_ute_total_t = 0.0

        for ute_id in range(n_ute):
            gt_value = float(results_dict[t].get(f"Geracao UTE {ute_id+1}", 0.0))
            yt_value = float(results_dict[t].get(f"Acionamento UTE {ute_id+1}", 0.0))

            cvu = float(system["UTE"][ute_id].get("CVU", 0.0))
            cstart = float(system["UTE"][ute_id].get("Cstart", 0.0))
            capac = float(system["UTE"][ute_id].get("Capac", 0.0))

            custo_var = gt_value * cvu
            custo_start = yt_value * cstart * capac
            custo_total_ute = custo_var + custo_start

            results_dict[t][f"Custo variavel UTE {ute_id+1}"] = round(custo_var, 8)
            results_dict[t][f"Custo start UTE {ute_id+1}"] = round(custo_start, 8)
            results_dict[t][f"Custo total UTE {ute_id+1}"] = round(custo_total_ute, 8)

            geracao_ute_total_t += gt_value
            custo_var_ute_total_t += custo_var
            custo_start_ute_total_t += custo_start

        deficit_total_t = sum(deficit_bus[(b, t)] for b in range(nb))
        curt_total_t = sum(curt_bus[(b, t)] for b in range(nb))

        cdef = float(system["DGer"].get("CDef", 0.0))
        ccur = float(system["DGer"].get("Ccur", 0.0))
        cflex = float(system["DGer"].get("Cflex", 0.0))

        custo_deficit_t = deficit_total_t * cdef
        custo_curt_t = curt_total_t * ccur
        custo_flex_t = cflex * (s_up[t] + s_down[t])

        demanda_t = float(system["DGer"]["Carga"][t])
        demanda_liq_t = float(system["DGer"]["Carga_liquida"][t])
        wind_disp_t = max(demanda_t - demanda_liq_t, 0.0)

        results_dict[t]["Geracao UTE Total"] = round(geracao_ute_total_t, 8)
        results_dict[t]["Geracao UHE Total"] = round(geracao_hidro_total_t, 8)

        results_dict[t]["Custo variavel UTE Total"] = round(custo_var_ute_total_t, 8)
        results_dict[t]["Custo start UTE Total"] = round(custo_start_ute_total_t, 8)
        results_dict[t]["Custo vertimento Total"] = round(custo_vert_total_t, 8)
        results_dict[t]["Custo start UHE Total"] = round(custo_start_hidro_total_t, 8)
        results_dict[t]["Custo deficit Total"] = round(custo_deficit_t, 8)
        results_dict[t]["Custo curtailment Total"] = round(custo_curt_t, 8)
        results_dict[t]["Custo flex Total"] = round(custo_flex_t, 8)

        results_dict[t]["Deficit Total"] = round(deficit_total_t, 8)
        results_dict[t]["Curt Total"] = round(curt_total_t, 8)
        results_dict[t]["Wind Disponivel"] = round(wind_disp_t, 8)
        results_dict[t]["Demanda"] = round(demanda_t, 8)
        results_dict[t]["Demanda Liquida"] = round(demanda_liq_t, 8)

    df_final = pd.DataFrame.from_dict(results_dict, orient="index").sort_index()

    #buses = system.get("WIND", {}).get("buses", [])
    buses = [
        int(w["buses"])
        for w in system.get("WIND", [])
        ]
    #shares = system.get("WIND", {}).get("shares", [])
    shares = [
        float(w["shares"])
        for w in system.get("WIND", [])
        ]
    if len(shares) > 0 and sum(shares) != 0:
        s = sum(shares)
        shares = [x / s for x in shares]

    for b in range(nb):
        col = f"Curt B{b+1}"
        if col not in df_final.columns:
            df_final[col] = 0.0

    df_final["Curt Total"] = df_final[[c for c in df_final.columns if re.fullmatch(r"Curt B\d+", c)]].sum(axis=1)

    for b, share in zip(buses, shares):
        df_final[f"Wind B{b}"] = share * df_final["Wind Disponivel"]
        curt_col = f"Curt B{b}"
        if curt_col not in df_final.columns:
            df_final[curt_col] = 0.0
        df_final[f"Wind Usada B{b}"] = (df_final[f"Wind B{b}"] - df_final[curt_col]).clip(lower=0)

    wind_cols = [c for c in df_final.columns if re.fullmatch(r"Wind B\d+", c)]
    used_cols = [c for c in df_final.columns if re.fullmatch(r"Wind Usada B\d+", c)]

    df_final["Wind Total"] = df_final[wind_cols].sum(axis=1) if wind_cols else df_final["Wind Disponivel"]
    df_final["Wind Usada"] = df_final[used_cols].sum(axis=1) if used_cols else (df_final["Wind Total"] - df_final["Curt Total"]).clip(lower=0)

    if "Slack Flex Up" not in df_final.columns:
        df_final["Slack Flex Up"] = 0.0
    if "Slack Flex Down" not in df_final.columns:
        df_final["Slack Flex Down"] = 0.0

    df_final["FOB parcial"] = (
        df_final.get("Custo variavel UTE Total", 0.0)
        + df_final.get("Custo start UTE Total", 0.0)
        + df_final.get("Custo vertimento Total", 0.0)
        + df_final.get("Custo start UHE Total", 0.0)
        + df_final.get("Custo deficit Total", 0.0)
        + df_final.get("Custo curtailment Total", 0.0)
        + df_final.get("Custo flex Total", 0.0)
    )

    columns_list = []

    for ute_id in range(n_ute):
        columns_list += [
            f"Ligado UTE {ute_id+1}",
            f"Acionamento UTE {ute_id+1}",
            f"Desacionamento UTE {ute_id+1}",
            f"Geracao UTE {ute_id+1}",
            f"Custo variavel UTE {ute_id+1}",
            f"Custo start UTE {ute_id+1}",
            f"Custo total UTE {ute_id+1}",
        ]

    for uhe_id in range(n_uhe):
        columns_list += [
            f"Vol turbinado UHE {uhe_id+1}",
            f"Vol vertido UHE {uhe_id+1}",
            f"Vol final UHE {uhe_id+1}",
            f"Geracao UHE {uhe_id+1}",
            f"Custo vertimento UHE {uhe_id+1}",
            f"Custo start UHE {uhe_id+1}",
        ]

    for b in range(nb):
        columns_list += [f"Deficit B{b+1}", f"Curt B{b+1}"]

    columns_list += [
        "Geracao UTE Total",
        "Geracao UHE Total",
        "Custo variavel UTE Total",
        "Custo start UTE Total",
        "Custo vertimento Total",
        "Custo start UHE Total",
        "Custo deficit Total",
        "Custo curtailment Total",
        "Custo flex Total",
        "FOB parcial",
        "Deficit Total",
        "Curt Total",
        "Wind Disponivel",
        "Wind Total",
        "Wind Usada",
        "Slack Flex Up",
        "Slack Flex Down",
        "Demanda",
        "Demanda Liquida",
    ]

    for b in buses:
        columns_list += [f"Wind B{b}", f"Wind Usada B{b}"]

    for uhe_id in range(n_uhe):
        nug = int(system["UHE"][uhe_id].get("Nmaq", 0))
        for g in range(nug):
            columns_list += [
                f"Geracao UHE {uhe_id+1} UG {g+1}",
                f"Turbinamento UHE {uhe_id+1} UG {g+1}",
                f"Ligada UHE {uhe_id+1} UG {g+1}",
                f"Start UHE {uhe_id+1} UG {g+1}",
                f"Stop UHE {uhe_id+1} UG {g+1}",
            ]

    columns_list = [c for c in columns_list if c in df_final.columns]
    df_final = df_final.reindex(columns=columns_list)

    return df_final

if __name__ == "__main__":
    print("Este modulo deve ser chamado por lower_layer.py apos a otimizacao.")