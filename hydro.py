def _hydro_unit_params(uhe: dict, nug_default: int = 5):
    """Parâmetros por unidade geradora (UG) para UC hidráulico simplificado (sem modo vazio).

    Se não houver dados específicos por UG, assume unidades idênticas.
    """
    prod = float(uhe.get("Prod", 0.0))
    engol_tot = float(uhe.get("Engol", 0.0))

    nug = int(uhe.get("Nmaq", nug_default))
    nug = max(nug, 1)

    # Se não tiver Q/P por máquina, deriva do total
    qmax = float(uhe.get("QmaxMaq", engol_tot / nug if nug > 0 else engol_tot))
    pmax = float(uhe.get("PmaxMaq", prod * qmax))

    pmin = float(uhe.get("PminMaq", 0.40 * pmax))
    qmin = float(uhe.get("QminMaq", pmin / prod if prod > 1e-9 else 0.0))

    ton = int(uhe.get("TonUG", uhe.get("TonHydro", 1)))
    toff = int(uhe.get("ToffUG", uhe.get("ToffHydro", 1)))

    # Estado inicial por UG (lista 0/1). Se não existir, cria a partir de PrevOnHydro.
    prev_list = uhe.get("PrevOnUG", None)
    if prev_list is None:
        prev_on = int(uhe.get("PrevOnHydro", 0))
        prev_on = max(0, min(prev_on, nug))
        prev_list = [1 if g < prev_on else 0 for g in range(nug)]
    else:
        prev_list = list(prev_list)
        if len(prev_list) < nug:
            prev_list = prev_list + [0] * (nug - len(prev_list))
        prev_list = [1 if int(x) else 0 for x in prev_list[:nug]]

    cstart = float(uhe.get("CHStart", 0.0))

    return {
        "nug": nug,
        "prod": prod,
        "Qmin": qmin,
        "Qmax": qmax,
        "Pmin": pmin,
        "Pmax": pmax,
        "Ton": max(0, ton),
        "Toff": max(0, toff),
        "PrevOnUG": prev_list,
        "Cstart": cstart,
    }
