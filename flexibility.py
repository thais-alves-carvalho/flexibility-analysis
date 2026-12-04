import pandas as pd
import re
import numpy as np
from scipy.stats import norm

def calcula_flexibilidade_sistema(df_final, system, delta_t=1.0):


    parsed_cols = []
    for c in df_final.columns:
        m = re.fullmatch(r"Geracao UTE (\d+)", c)
        if m:
            ute_idx = int(m.group(1)) - 1
            parsed_cols.append((c, ute_idx))

    parsed_cols = sorted(parsed_cols, key=lambda x: x[1])

    T = df_final.index
    U_up = pd.Series(0.0, index=T)
    D_down = pd.Series(0.0, index=T)

    for col, i in parsed_cols:
        p = df_final[col].astype(float)
        ute = system["UTE"][i]

        Pmax = float(ute["Capac"])
        Pmin = float(ute["Gmin"])
        RU = float(ute["RampUp"])
        RD = float(ute["RampDown"])

        ligada = p > 0.0

        F_up_i_t = np.where(
            ligada,
            np.minimum(RU * delta_t, Pmax - p),
            0.0
        )

        F_down_i_t = np.where(
            ligada,
            np.minimum(RD * delta_t, p - Pmin),
            0.0
        )

        U_up += F_up_i_t
        D_down += F_down_i_t

    return U_up, D_down

def calcula_requisitos_rampa(df_final):

    
    #NL = df_final["Demanda Liquida"]

    #deltaNL = NL.diff()

    carga_liquida = (
        df_final["Demanda Liquida"]
        .astype(float)
    )

    # Variação futura associada ao estado operativo em t
    deltaNL = (
        carga_liquida.shift(-1)
        - carga_liquida
    )

    Rup_req   = deltaNL.clip(lower=0)
    Rdown_req = (-deltaNL).clip(lower=0)

    return Rup_req, Rdown_req

def calcula_flexibilidade_uhe(df_final, system, uhe_id=0):
    import re
    import numpy as np

    uhe = system["UHE"][uhe_id]

    if "PmaxMaq" in uhe and "PminMaq" in uhe:
        Pmax = float(uhe["PmaxMaq"])
        Pmin = float(uhe["PminMaq"])
    else:
        nmaq = int(uhe.get("Nmaq", 1))
        prod = float(uhe.get("Prod", 0.0))
        engol = float(uhe.get("Engol", 0.0))
        Pmax = prod * (engol / max(nmaq, 1))
        Pmin = 0.0

    on_cols = sorted(
        [c for c in df_final.columns if re.fullmatch(rf"Ligada UHE {uhe_id+1} UG \d+", c)],
        key=lambda c: int(c.split()[-1])
    )

    gen_cols = sorted(
        [c for c in df_final.columns if re.fullmatch(rf"Geracao UHE {uhe_id+1} UG \d+", c)],
        key=lambda c: int(c.split()[-1])
    )

    if len(on_cols) == 0 or len(gen_cols) == 0:
        zero = np.zeros(len(df_final))
        return {
            "k_on": zero,
            "U_up_uhe": zero,
            "D_down_uhe": zero,
            "k_on_mean": 0.0,
            "headroom_mean": 0.0,
            "footroom_mean": 0.0,
        }

    on = df_final[on_cols].fillna(0.0).to_numpy(dtype=float)
    gen = df_final[gen_cols].fillna(0.0).to_numpy(dtype=float)

    k_on = on.sum(axis=1)
    headroom = (on * Pmax - gen).sum(axis=1)
    footroom = (gen - on * Pmin).sum(axis=1)

    headroom = np.maximum(headroom, 0.0)
    footroom = np.maximum(footroom, 0.0)

    return {
        "k_on": k_on,
        "U_up_uhe": headroom,
        "D_down_uhe": footroom,
        "k_on_mean": float(np.mean(k_on)),
        "headroom_mean": float(np.mean(headroom)),
        "footroom_mean": float(np.mean(footroom)),
    }



def calcula_LOFPO(
    df_final,
    system,
    alpha_cvar=0.95,
    delta_t=1.0,
    dt_hours=1.0,
    burn_in=6,
    n_periodos_avaliacao=None,
):
    """Calcula indicadores usando a Equacao 3.26 na forma prospectiva.

    A margem disponivel no estado t e comparada com a rampa da carga
    liquida entre t e t+1. Com 48 pontos, existem 47 transicoes; apos
    6 transicoes de aquecimento, sao avaliadas as 40 seguintes.
    """
    # 1) Margens disponiveis no estado operativo t
    U_up_ute, D_down_ute = calcula_flexibilidade_sistema(
        df_final, system, delta_t
    )

    param_flex_uhe = calcula_flexibilidade_uhe(df_final, system, 0)
    U_up_uhe = pd.Series(
        param_flex_uhe["U_up_uhe"], index=df_final.index, dtype=float
    )
    D_down_uhe = pd.Series(
        param_flex_uhe["D_down_uhe"], index=df_final.index, dtype=float
    )

    U_up = U_up_ute + U_up_uhe
    D_down = D_down_ute + D_down_uhe

    # 2) Requisitos da transicao t -> t+1 (Equacao 3.26)
    Rup_req, Rdown_req = calcula_requisitos_rampa(df_final)

    # 3) Alinhamento: margem em t versus requisito de t para t+1
    df = pd.concat(
        [
            U_up.rename("U_up"),
            D_down.rename("D_down"),
            Rup_req.rename("Rup"),
            Rdown_req.rename("Rdown"),
        ],
        axis=1,
    ).dropna()

    inicio = int(burn_in)
    fim =  int(n_periodos_avaliacao)
    df = df.iloc[inicio:fim].copy()

    if len(df) != (fim-inicio-1):
        raise ValueError(
            "Horizonte insuficiente para os indicadores: "
            f"esperados {n_periodos_avaliacao} intervalos, obtidos {len(df)}."
        )

    # 4) Estatistica das rampas liquidas
    deltaP = df["Rup"] - df["Rdown"]
    mu = float(deltaP.mean())
    sigma = float(deltaP.std())
    sigma_eff = max(sigma, 1e-9)

    # 5) LOFPO por transicao
    LOFPO_up_t = 1.0 - norm.cdf(
        (df["U_up"] - df["Rup"]) / sigma_eff
    )
    LOFPO_down_t = 1.0 - norm.cdf(
        (df["D_down"] - df["Rdown"]) / sigma_eff
    )

    # 6) Deficits fisicos. Nao confundir com s_up e s_down da meta alpha.
    df["Df_up"] = (df["Rup"] - df["U_up"]).clip(lower=0.0)
    df["Df_down"] = (df["Rdown"] - df["D_down"]).clip(lower=0.0)

    # 7) IRRE
    irre_up_hours = (df["Df_up"] > 0.0).sum() * dt_hours
    irre_down_hours = (df["Df_down"] > 0.0).sum() * dt_hours
    p_up = (df["Df_up"] > 0.0).mean()
    p_down = (df["Df_down"] > 0.0).mean()

    # 8) VaR/CVaR dos deficits
    def cvar(series, alpha):
        x = np.asarray(series, dtype=float)
        var = np.quantile(x, alpha)
        tail = x[x >= var]
        return (float(tail.mean()) if tail.size else 0.0, float(var))

    efs_up, var_up = cvar(df["Df_up"], alpha_cvar)
    efs_down, var_down = cvar(df["Df_down"], alpha_cvar)

    return {
        "mu": mu,
        "sigma": sigma,
        "k_on": param_flex_uhe["k_on"],
        "k_on_mean": param_flex_uhe["k_on_mean"],
        "headroom_mean": param_flex_uhe["headroom_mean"],
        "footroom_mean": param_flex_uhe["footroom_mean"],
        "Disp_up_max": float(df["U_up"].max()),
        "Disp_down_max": float(df["D_down"].max()),
        "Disp_up_min": float(df["U_up"].min()),
        "Disp_down_min": float(df["D_down"].min()),
        "LOFPO_up_mean": float(np.mean(LOFPO_up_t)),
        "LOFPO_down_mean": float(np.mean(LOFPO_down_t)),
        "T": len(df),
        "IRRE_up_hours": float(irre_up_hours),
        "IRRE_down_hours": float(irre_down_hours),
        "IRRE_up_rate": float(p_up),
        "IRRE_down_rate": float(p_down),
        "VaR_up_alpha": var_up,
        "VaR_down_alpha": var_down,
        "EFS_up_CVaR_alpha": efs_up,
        "EFS_down_CVaR_alpha": efs_down,
        "df_detail": df,
    }

