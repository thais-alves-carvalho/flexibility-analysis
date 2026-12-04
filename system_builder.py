# src/data/system_builder.py
from pathlib import Path

import pandas as pd

from .loaders import dados_carga_bruta_e_liquida

def get_planning_system(
    xlsx_file=None, load_scenario=None, load_xlsx_file=None
):
    if xlsx_file is None:
        BASE_DIR = Path(__file__).parent

        xlsx_file = (
            BASE_DIR
            / "system_builder_template.xlsx"
        )

    if isinstance(xlsx_file, (str, Path)):
        xlsx_file = Path(xlsx_file)
        if not xlsx_file.is_file():
            raise FileNotFoundError(
                f"Planilha do sistema não encontrada: {xlsx_file}"
            )

    xls = pd.ExcelFile(xlsx_file)

    # restante do código permanece igual
    system = {
        "config": pd.read_excel(xls, "CONFIG")
                .set_index("Parametro")["Valor"]
                .to_dict(),
        
        "UTE": pd.read_excel(xls,"UTE").to_dict("records"),

        "UHE": pd.read_excel(xls,"UHE").to_dict("records"),
        "UHE_AFL": pd.read_excel(xls,"UHE_AFL").to_dict("records"),
        "WIND": pd.read_excel(xls,"WIND").to_dict("records"),
        
        "DBAR": pd.read_excel(xls,"DBAR"),
        "DLIN": pd.read_excel(xls,"DLIN"),
        "LOAD_DIST": pd.read_excel(xls,"LOAD_DIST"),
        "GEN_BUSES": pd.read_excel(xls,"GEN_BUSES"),

    }

    #req= dados_carga_bruta_e_liquida(system["config"]['load_scenario'])

    # Se o front não enviar um cenário,
    # utiliza o valor definido na aba CONFIG.
    if load_scenario is None:
        load_scenario = system[
            "config"
        ].get("load_scenario")

    if load_scenario is None:
        raise ValueError(
            "Nenhum cenário de carga foi informado "
            "pelo app ou pela aba CONFIG."
        )

    # Padroniza o valor vindo do Excel/Streamlit.
    load_scenario = str(
        load_scenario
    ).strip()

    # Registra no sistema o cenário efetivamente usado.
    system["config"]["load_scenario"] = (
        load_scenario
    )

    print(
        "Cenário de carga enviado ao loader:",
        repr(load_scenario),
    )

    req = dados_carga_bruta_e_liquida(
        load_scenario,
        xlsx_file=load_xlsx_file,
    )

    if req is None:
        raise ValueError(
            "dados_carga_bruta_e_liquida retornou None "
            f"para o cenário '{load_scenario}'."
        )

    campos_obrigatorios = [
        "Carga",
        "Carga_liquida",
        "Rup",
        "Rdown",
        "Rup_faixa",
        "Rdown_faixa",
        "faixas",
    ]

    campos_ausentes = [
        campo
        for campo in campos_obrigatorios
        if campo not in req
    ]

    if campos_ausentes:
        raise KeyError(
            "O loader não retornou os campos esperados "
            f"para '{load_scenario}': {campos_ausentes}. "
            f"Campos encontrados: {list(req.keys())}"
        )


    DGer = {
        "CDef": system["config"]["CDef"],
        "Carga": req["Carga"],
        "Carga_liquida": req["Carga_liquida"],
        "Rup": req["Rup"],
        "Rdown": req["Rdown"],
        "Rup_faixa": req["Rup_faixa"],
        "Rdown_faixa": req["Rdown_faixa"],
        "faixas": req["faixas"],
        "alpha_up": system["config"]["alpha_up"],
        "alpha_down": system["config"]["alpha_down"],
        "Cflex": system["config"]["Cflex"],
        }

    system["DGer"]=DGer
    system["load_scenario_name"]=load_scenario
    return system



    

if __name__ == "__main__":

    system=get_planning_system()