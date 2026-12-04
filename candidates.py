def generate_candidates(system, df_final, selected_ids):

    candidates = []

    for i, ute in enumerate(system["UTE"]):
        uid = ute["id"]
        if uid not in selected_ids:
            continue
        posicao_usina = selected_ids.index(uid)    
        serie = df_final[f"Geracao UTE {posicao_usina+1}"]
        gmin = ute["Gmin"]
        pmax = ute["Capac"]

        frac_no_min = (serie <= gmin * 1.05).mean()

        # 🔹 Candidato A: reduzir Gmin
        if frac_no_min > 0.25 and gmin > 0.15 * pmax:
            candidates.append({
                "type": "reduce_Gmin",
                "ute_index": i,
                "new_Gmin": gmin * 0.7,
                "cost": ute["Custo"] * 0.04,
                "reason": "UTE travada no mínimo"
            })

        # 🔹 Candidato C: substituição
        if ute["RampDown"] < 0.3 * ute["Capac"]:
            candidates.append({
                "type": "replace_UTE",
                "ute_index": i,
                "new_type": "gas_flex",
                "cost": 1.2,
                "reason": "Baixa flexibilidade descendente"
            })

    # 🔹 Candidato B: adicionar UTE flexível nova
    candidates.append({
        "type": "add_UTE",
        #"ute_template": {
        #    "id": "gas_flex_new",
        #    "Capac": 30,
        #    "Gmin": 5,
        #    "RampUp": 30,
        #    "RampDown": 30,
        #    "Custo": 1.2,
        #    "life": 25,
        #    "v": 0.05,
        #    "K_i": 5000
        #},
        "ute_template": {
            "id": "gas_flex_new",

            # Capacidade instalada
            "Capac": 30.0,          # MW

            # Custos
            "Custo": 1.20,          # M$/MW-ano (investimento anualizado)
            "CVU": 85.0,            # $/MWh (gás natural flexível)

            # Limites operativos
            "Gmin": 5.0,            # MW (baixo mínimo técnico → alta flexibilidade descendente)
            "RampUp": 30.0,         # MW/h
            "RampDown": 30.0,       # MW/h

            # Restrições de compromisso (unit commitment)
            "Ton": 1,               # h (partida rápida)
            "Toff": 1,              # h (desligamento rápido)

            # Condições iniciais (antes do horizonte de simulação)
            "PrevStatus": 0,        # desligada
            "PrevHours": 0,         # horas desligada
            "PrevGen": 0.0,         # MW

            # Energia anual equivalente
            "K_i": 5000,            # h/ano

            # Parâmetros financeiros
            "life": 25,             # anos
            "v": 0.05,              # taxa de desconto

            # Curvas discretizadas de rampa (necessárias no seu modelo)
            "TrUp": [10, 20, 30],   # MW possíveis de subida
            "TrDn": [30, 20, 10, 0] # MW possíveis de descida
        },
        "cost": 1.5,
        "reason": "Reforço direto de flexibilidade DOWN"
    })

    return candidates

def apply_candidate(system, selected_ids, cand):

    if cand["type"] == "reduce_Gmin":
        i = cand["ute_index"]
        system["UTE"][i]["Gmin"] = cand["new_Gmin"]

    elif cand["type"] == "replace_UTE":
        i = cand["ute_index"]
        old_id = system["UTE"][i]["id"]

        # Remove antiga
        selected_ids.remove(old_id)

        # Insere nova
        #system["UTE"][i] = {
        #    "id": "gas_flex_rep",
        #    "Capac": 30,
        #    "Gmin": 5,
        #    "RampUp": 30,
        #    "RampDown": 30,
        #    "Custo": 1.2,
        #    "life": 25,
        #    "v": 0.05,
        #    "K_i": 5000
        #}

        system["UTE"][i] = {
            "id": "gas_flex_rep",

            # Capacidade
            "Capac": 30.0,          # MW

            # Custos
            "Custo": 1.20,          # M$/MW-ano (investimento anualizado)
            "CVU": 85.0,            # $/MWh (coerente com gás flexível)

            # Limites operativos
            "Gmin": 5.0,            # MW (baixo -> alta flexibilidade descendente)
            "RampUp": 30.0,         # MW/h
            "RampDown": 30.0,       # MW/h

            # Restrições de compromisso
            "Ton": 1,               # h (partida rápida)
            "Toff": 1,              # h

            # Estado inicial (operação)
            "PrevStatus": 0,        # desligada no início
            "PrevHours": 0,         # horas desligada
            "PrevGen": 0.0,         # MW

            # Energia anual disponível
            "K_i": 5000,            # h/ano

            # Dados financeiros
            "life": 25,             # anos
            "v": 0.05,              # taxa de desconto

            # Curvas discretizadas de rampa (usadas no compromisso)
            "TrUp":  [10, 20, 30],  # MW possíveis de subida
            "TrDn":  [30, 20, 10, 0]# MW possíveis de descida
        }

        selected_ids.append(system["UTE"][i]["id"])

    elif cand["type"] == "add_UTE":
        system["UTE"].append(cand["ute_template"])
        selected_ids.append(cand["ute_template"]["id"])
