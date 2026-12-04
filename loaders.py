import pandas as pd
import numpy as np
from pathlib import Path
import matplotlib.pyplot as plt

# =========================
# Leitura simples via Excel
# =========================
EXCEL_PATH = "Semanas_Representativas_48horas_corrigida.xlsx"
BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"

def dados_carga_bruta_e_liquida(load_scenario, xlsx_file=None):

    aba = load_scenario
    if xlsx_file is None:
        xlsx_file = DATA_DIR / EXCEL_PATH
    elif isinstance(xlsx_file, (str, Path)):
        xlsx_file = Path(xlsx_file)

    if isinstance(xlsx_file, Path) and not xlsx_file.is_file():
        raise FileNotFoundError(
            f"Planilha de séries de carga não encontrada: {xlsx_file}"
        )

    if hasattr(xlsx_file, "seek"):
        xlsx_file.seek(0)

    #aba = "P05_Carga"
    # Leitura dados ons

    ons_curve = pd.read_excel(
    xlsx_file,
    sheet_name=aba)

    load = pd.DataFrame()
    net_load = pd.DataFrame()

    print(
        "Cenário recebido:",
        repr(load_scenario),
    )

    print(
        "Tipo de ons_curve:",
        type(ons_curve),
    )

    if isinstance(ons_curve, pd.DataFrame):
        print(
            "Colunas disponíveis:",
            ons_curve.columns.tolist(),
        )
    
    load['load'] = ons_curve["carga_bruta_escalada"]
    net_load['load'] =  ons_curve["carga_liq_escalada"]  
    
    load_curve = list(load['load'])
    net_load_curve = list(net_load['load']) 
 
    plt.figure(figsize=(10,6))
    plt.plot(load_curve)
    plt.plot(net_load_curve)
    # --- Calcular rampas ---
    net_load['delta'] = net_load['load'].diff()   # diferença entre horas consecutivas

    # Rup: apenas valores positivos
    net_load['Rup'] = net_load['delta'].apply(lambda x: x if x > 0 else 0)
    rup_sys_curve = list(net_load['Rup'])  # convertendo para MW
    # Rdown: apenas valores negativos
    net_load['Rdown'] = net_load['delta'].apply(lambda x: x if x < 0 else 0)
    rdown_sys_curve = list(net_load['Rdown'])  # convertendo para MW



    # --- Definir bins automaticamente com base nos dados ---
    min_val = net_load['load'].min()
    max_val = net_load['load'].max()

    # Criar bins de 100 MW em 100 MW (ajuste conforme necessário)
    bins = np.arange(min_val, max_val+20, 20)
    labels = [(bins[i]+bins[i+1])/2 for i in range(len(bins)-1)]

    net_load['bin'] = pd.cut(net_load['load'], bins=bins, labels=labels)

    # --- Calcular rampas por faixa ---
    #ramp_stats = net_load.groupby('bin', observed=True)['delta'].agg(['min','max']).reset_index()

    # Criar dicionários Rup e Rdown
    #Rup_por_faixa = dict(zip(ramp_stats['bin'], ramp_stats['max']))
    #Rdown_por_faixa = dict(zip(ramp_stats['bin'], ramp_stats['min']))
    rup_stats = (
        net_load
        .groupby('bin', observed=True)['Rup']
        .max()
        .reset_index()
    )

    rdown_stats = (
        net_load
        .groupby('bin', observed=True)['Rdown']
        .min()
        .reset_index()
    )

    Rup_por_faixa = dict(
        zip(
            rup_stats["bin"],
            rup_stats["Rup"]
        )
    )

    Rdown_por_faixa = {
        k: abs(v)
        for k, v in zip(
            rdown_stats["bin"],
            rdown_stats["Rdown"]
        )
    }
    print("Rup_por_faixa:", Rup_por_faixa)
    print("Rdown_por_faixa:", Rdown_por_faixa)


    ## --- Gráfico ---
    #plt.figure(figsize=(10,6))

    ## Rup (positivos)
    #plt.scatter(net_load['load'], net_load['Rup'], color='green', alpha=0.6, label='Rup (Ramp-up)')

    ## Rdown (negativos)
    #plt.scatter(net_load['load'], net_load['Rdown'], color='red', alpha=0.6, label='Rdown (Ramp-down)')

    #plt.axhline(0, color='black', linewidth=0.8)
    #plt.xlabel("Carga líquida (MW)")
    #plt.ylabel("Rampa (MW/h)")
    #plt.title("Net Load Fluctuation Domain - Carga Líquida com Envelopes")
    #plt.legend()
    #plt.grid(True)
    #plt.show()

    return {"Carga": load_curve,
            "Carga_liquida": net_load_curve,
            "Rup": rup_sys_curve,
            "Rdown": rdown_sys_curve,   
            "Rup_faixa": Rup_por_faixa, 
            "Rdown_faixa": Rdown_por_faixa, 
            "bins": bins, 
            "faixas": labels}

if __name__ == "__main__":

    dados_carga_bruta_e_liquida("P05_Carga")