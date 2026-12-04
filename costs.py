import pandas as pd
import numpy as np
from pathlib import Path
import matplotlib.pyplot as plt
import re



def summarize_run_cost_ute_vert(df_final: pd.DataFrame, dt_hours: float = 1.0) -> dict:
    cols = df_final.columns

    ute_gen = [c for c in cols if re.fullmatch(r"Geracao UTE \d+", c)]
    ute_cost_var = [c for c in cols if re.fullmatch(r"Custo variavel UTE \d+", c)]
    ute_cost_start = [c for c in cols if re.fullmatch(r"Custo start UTE \d+", c)]
    ute_cost_total = [c for c in cols if re.fullmatch(r"Custo total UTE \d+", c)]
    uhe_gen = [c for c in cols if re.fullmatch(r"Geracao UHE \d+", c)]
    uhe_start = [c for c in cols if re.fullmatch(r"Custo start UHE \d+", c)]
    vert_cost = [c for c in cols if re.fullmatch(r"Custo vertimento UHE \d+", c)]
    deficit_cols = [c for c in cols if re.fullmatch(r"Deficit B\d+", c)]

    out = {}
    out["Custo_UTE_variavel_total"] = float(df_final[ute_cost_var].sum().sum()) if ute_cost_var else 0.0
    out["Custo_UTE_start_total"] = float(df_final[ute_cost_start].sum().sum()) if ute_cost_start else 0.0
    out["Custo_UTE_total"] = float(df_final[ute_cost_total].sum().sum()) if ute_cost_total else 0.0
    out["Custo_vert_total"] = float(df_final[vert_cost].sum().sum()) if vert_cost else 0.0
    out["Custo_total"] = out["Custo_UTE_total"] + out["Custo_vert_total"]

    out["Energia_UTE_MWh"] = float(df_final[ute_gen].sum().sum() * dt_hours) if ute_gen else 0.0
    out["Energia_UHE_MWh"] = float(df_final[uhe_gen].sum().sum() * dt_hours) if uhe_gen else 0.0
    out["Starts_UHE_costados"] = float(df_final[uhe_start].sum().sum()) if uhe_start else 0.0
    out["Deficit_MWh"] = float(df_final[deficit_cols].sum().sum() * dt_hours) if deficit_cols else 0.0

    if "Wind Disponivel" in cols and "Wind Usada" in cols:
        wind_disp = float(df_final["Wind Disponivel"].sum() * dt_hours)
        wind_used = float(df_final["Wind Usada"].sum() * dt_hours)
        out["Curt_MWh"] = max(0.0, wind_disp - wind_used)
    else:
        out["Curt_MWh"] = np.nan

    return out


