KEEP_KEYS = [
    "mu", "sigma",
    "Disp_up_max", "Disp_down_max", "Disp_up_min", "Disp_down_min",
    "LOFPO_up_mean", "LOFPO_down_mean",
    "T",
    "IRRE_up_hours", "IRRE_down_hours",
    "IRRE_up_rate", "IRRE_down_rate",
    "VaR_up_alpha", "VaR_down_alpha",
    "EFS_up_CVaR_alpha", "EFS_down_CVaR_alpha"
]

def pick_indices(indices_flex, keys=KEEP_KEYS, prefix=""):
    out = {}
    for k in keys:
        if k in indices_flex:
            v = indices_flex[k]
            # converte np.float64 etc
            if hasattr(v, "item"):
                try: v = v.item()
                except Exception: pass
            out[prefix + k] = v
    return out