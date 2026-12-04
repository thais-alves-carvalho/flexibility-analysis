import plotly.graph_objects as go
import pandas as pd

def plot_balanco_energia(op_system,df_final, n_uhe, n_ute):
    fig = go.Figure()
    #eixo_x = pd.date_range(start="2025-10-13 00:00", periods=168, freq="h")
    eixo_x = pd.date_range(
        start="2025-10-13 00:00",
        periods=len(df_final),
        freq="h",
    )[7:-1]
    f_plot = df_final.iloc[7:len(df_final)-1].copy()

    # Áreas empilhadas: geração UTE
    for i in range(n_ute):
        fig.add_trace(go.Scatter(
            x=eixo_x,
            y=f_plot[f"Geracao UTE {i+1}"],
            mode='lines',
            stackgroup='one',
            name=f"UTE-{op_system['UTE'][i]['id']}"
            
        ))



    # Áreas empilhadas: geração UHE
    for i in range(n_uhe):
        fig.add_trace(go.Scatter(
            x=eixo_x,
            y=f_plot[f"Geracao UHE {i+1}"],
            mode='lines',
            stackgroup='one',  # empilhamento
            name=f"UHE-{i+1}"
        ))


    # Áreas empilhadas: geração WIND

    fig.add_trace(go.Scatter(
            x=eixo_x,
            y=f_plot["Wind Usada"],
            mode='lines',
            stackgroup='one',
            name="WIND usada"
        ))


    # Linha: Demanda total
    fig.add_trace(go.Scatter(
        x=eixo_x,
        y=f_plot["Demanda"],
        mode='lines',
        name="Demanda",
        line=dict(color='black', width=2, dash='solid')
    ))

    # Linha: Demanda líquida (se existir no df_final)
    if "Demanda Liquida" in f_plot.columns:
        fig.add_trace(go.Scatter(
            x=eixo_x,
            y=f_plot["Demanda Liquida"],
            mode='lines',
            name="Demanda Líquida",
            line=dict(color='red', width=2, dash='dash')
        ))

    # Layout
    fig.update_layout(
        title="Balanço de Energia - SISTEMA",
        xaxis_title="Tempo",
        yaxis_title="Potência (MW)",
        legend=dict(orientation="h", yanchor="bottom", y=-0.2, xanchor="center", x=0.5),
        hovermode="x unified"
    )

    return fig

def plot_hydro_generation_stack_by_ug(df_final, system, uhe_id=0):
    """
    Gráfico empilhado da geração hidráulica por Unidade Geradora (UG).
    """
    import plotly.graph_objects as go
    import pandas as pd

    nug = int(system["UHE"][uhe_id].get("Nmaq", 0))
    if nug == 0:
        return None

    eixo_x = pd.date_range(
        start="2025-10-13 00:00",
        periods=len(df_final),
        freq="h"
    )

    fig = go.Figure()

    for g in range(nug):
        col = f"Geracao UHE {uhe_id+1} UG {g+1}"
        if col not in df_final.columns:
            continue

        fig.add_trace(go.Scatter(
            x=eixo_x,
            y=df_final[col],
            stackgroup="one",
            mode="lines",
            name=f"UG {g+1}"
        ))

    fig.update_layout(
        title={
            "text": f"Geração Hidráulica – UHE {uhe_id+1} (por Unidade Geradora)",
            "x": 0.5
        },
        xaxis_title="Hora",
        yaxis_title="Potência (MW)",
        height=600
    )

    return fig

def plot_hydro_status_by_ug(df_final, system, uhe_id=0):
    """
    Gráfico de status ON/OFF (0/1) das Unidades Geradoras hidráulicas.
    """
    import plotly.graph_objects as go
    import pandas as pd

    nug = int(system["UHE"][uhe_id].get("Nmaq", 0))
    if nug == 0:
        return None

    eixo_x = pd.date_range(
        start="2025-10-13 00:00",
        periods=len(df_final),
        freq="h"
    )

    fig = go.Figure()

    for g in range(nug):
        col = f"Ligada UHE {uhe_id+1} UG {g+1}"
        if col not in df_final.columns:
            continue

        fig.add_trace(go.Scatter(
            x=eixo_x,
            y=df_final[col],
            mode="lines+markers",
            name=f"UG {g+1}"
        ))

    fig.update_layout(
        title={
            "text": f"Status das Unidades Geradoras – UHE {uhe_id+1}",
            "x": 0.5
        },
        xaxis_title="Hora",
        yaxis_title="Status (0 = OFF, 1 = ON)",
        yaxis=dict(
            tickmode="array",
            tickvals=[0, 1]
        ),
        height=500
    )

    return fig