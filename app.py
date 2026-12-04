from pathlib import Path
import traceback

import pandas as pd
import streamlit as st
from copy import deepcopy
from data.system_builder import get_planning_system
from models.lower_layer import solve_lower_layer
from outputs.plots import plot_balanco_energia
from metrics.costs import summarize_run_cost_ute_vert
from metrics.summaries import pick_indices
import json
from datetime import datetime

from pathlib import Path #para não sobrescrever
from uuid import uuid4


# ==========================================================
# CONFIGURAÇÃO DA PÁGINA
# ==========================================================
st.set_page_config(
    page_title="Simulador de Flexibilidade",
    page_icon="⚡",
    layout="wide",
)


# ==========================================================
# ESTADO DA APLICAÇÃO
# ==========================================================
if "system" not in st.session_state:
    st.session_state.system = None

if "resultados" not in st.session_state:
    st.session_state.resultados = None

if "arquivo_entrada" not in st.session_state:
    st.session_state.arquivo_entrada = None


# ==========================================================
# CABEÇALHO
# ==========================================================
st.title("Simulador de Flexibilidade Operativa")

st.write(
    "Carregue os dados do sistema, escolha o horizonte "
    "e execute o modelo de otimização."
)


# ==========================================================
# FUNÇÕES AUXILIARES
# ==========================================================
def validar_system(system, total_points):
    erros = []

    if system is None:
        erros.append(
            "O sistema não foi carregado."
        )

        return erros

    if "DGer" not in system:
        erros.append(
            "O sistema não possui os dados gerais DGer."
        )

        return erros

    carga = system["DGer"].get("Carga")
    carga_liquida = system["DGer"].get(
        "Carga_liquida"
    )

    if carga is None:
        erros.append(
            "A série de carga não foi encontrada."
        )

    elif len(carga) < total_points:
        erros.append(
            f"A série de carga possui {len(carga)} horas, "
            f"mas o horizonte selecionado requer "
            f"{total_points} horas."
        )

    if carga_liquida is None:
        erros.append(
            "A série de carga líquida não foi encontrada."
        )

    elif len(carga_liquida) < total_points:
        erros.append(
            f"A série de carga líquida possui "
            f"{len(carga_liquida)} horas, mas o horizonte "
            f"selecionado requer {total_points} horas."
        )

    load_dist = system.get("LOAD_DIST")

    if load_dist is None:
        erros.append(
            "A tabela LOAD_DIST não foi encontrada."
        )

    elif isinstance(load_dist, pd.DataFrame):
        if load_dist.empty:
            erros.append(
                "A tabela LOAD_DIST está vazia."
            )

        elif "share" not in load_dist.columns:
            erros.append(
                "A tabela LOAD_DIST não possui "
                "a coluna 'share'."
            )

        else:
            shares = pd.to_numeric(
                load_dist["share"],
                errors="coerce",
            )

            if shares.isna().any():
                linhas_invalidas = (
                    shares[shares.isna()]
                    .index
                    .tolist()
                )

                erros.append(
                    "Existem valores inválidos na coluna "
                    f"'share' de LOAD_DIST. Linhas: "
                    f"{linhas_invalidas}."
                )

            else:
                soma_shares = float(
                    shares.sum()
                )

                if abs(soma_shares - 1.0) > 1e-6:
                    erros.append(
                        "A distribuição da carga soma "
                        f"{soma_shares:.6f}, "
                        "mas deveria somar 1."
                    )

    else:
        erros.append(
            "LOAD_DIST possui um formato inesperado. "
            "O valor esperado é um DataFrame."
        )

    return erros


def calcular_resumo(df_final):
    resumo = {
        "Geracao_Termica": 0.0,
        "Geracao_Hidraulica": 0.0,
        "Deficit": 0.0,
        "Curtailment": 0.0,
    }

    if df_final is None or df_final.empty:
        return resumo

    colunas_termicas = [
        coluna
        for coluna in df_final.columns
        if str(coluna).startswith("Geracao UTE")
    ]

    colunas_hidraulicas = [
        coluna
        for coluna in df_final.columns
        if str(coluna).startswith("Geracao UHE")
    ]

    colunas_deficit = [
        coluna
        for coluna in df_final.columns
        if str(coluna).startswith("Deficit")
    ]

    colunas_corte = [
        coluna
        for coluna in df_final.columns
        if (
            "Curt" in str(coluna)
            or "Corte" in str(coluna)
        )
    ]

    if colunas_termicas:
        resumo["Geracao_Termica"] = (
            df_final[colunas_termicas]
            .apply(pd.to_numeric, errors="coerce")
            .fillna(0.0)
            .sum()
            .sum()
        )

    if colunas_hidraulicas:
        resumo["Geracao_Hidraulica"] = (
            df_final[colunas_hidraulicas]
            .apply(pd.to_numeric, errors="coerce")
            .fillna(0.0)
            .sum()
            .sum()
        )

    if colunas_deficit:
        resumo["Deficit"] = (
            df_final[colunas_deficit]
            .apply(pd.to_numeric, errors="coerce")
            .fillna(0.0)
            .sum()
            .sum()
        )

    if colunas_corte:
        resumo["Curtailment"] = (
            df_final[colunas_corte]
            .apply(pd.to_numeric, errors="coerce")
            .fillna(0.0)
            .sum()
            .sum()
        )

    return resumo


# ==========================================================
# PAINEL LATERAL
# ==========================================================
# ==========================================================
# PAINEL LATERAL
# ==========================================================
with st.sidebar:
    st.header("Configurações")

    nome_cenario = st.text_input(
        "Nome do cenário",
        value="cenario_base",
        key="nome_cenario",
    )

    horizonte_dias = st.number_input(
        "Horizonte em dias",
        min_value=1,
        max_value=31,
        value=2,
        step=1,
        key="horizonte_dias",
    )

    total_points = int(
        horizonte_dias * 24
    )

    st.caption(
        f"Horizonte selecionado: "
        f"{total_points} horas."
    )

    st.divider()

    policy = st.selectbox(
        label="Política de operação intraplanta",
        options=[
            "free",
            "compact",
            "dispersed",
        ],
        index=0,
        format_func=lambda valor: {
            "free": "Livre",
            "compact": "Compacta",
            "dispersed": "Dispersa",
        }.get(valor, valor),
        key="policy",
    )

    cenario_carga = st.selectbox(
        label="Cenário de carga",
        options=[

            "P05_Carga",
            "P50_Carga",
            "P95_Carga",
            "Maior_Renovavel",
            "Menor_Renovavel",
            "Maior_Rampa"
        ],

        index=0,
        key="cenario_carga",
    )
    st.subheader(
        "Parâmetros da UHE"
    )

    Nmaq = st.selectbox(
        label="Número de máquinas da UHE",
        options=[
            3,
            4,
            5,
            6,
        ],
        index=2,
        key="nmaq",
    )

    pmin = st.selectbox(
        label="Geração mínima relativa (Pmin)",
        options=[
            0.3,
            0.4,
            0.5,
            0.6,
        ],
        index=1,
        format_func=lambda valor: (
            f"{valor:.1f}"
        ),
        key="pmin",
    )

    alpha = st.selectbox(
        label="Fator de flexibilidade (α)",
        options=[
            0.0,
            0.3,
            0.5,
            0.7,
            0.8,
        ],
        index=0,
        format_func=lambda valor: (
            f"{valor:.1f}"
        ),
        key="alpha",
    )

    st.divider()

    arquivo = st.file_uploader(
        "Planilha do sistema",
        type=["xlsx"],
        key="arquivo_sistema_widget",
    )

    arquivo_carga = st.file_uploader(
        "Planilha de séries de carga",
        type=["xlsx"],
        key="arquivo_carga_widget",
    )


# ==========================================================
# CARREGAMENTO DOS DADOS
# ==========================================================
st.header("1. Dados de entrada")

if arquivo is not None and arquivo_carga is not None:
    st.session_state.system = None
    st.session_state.resultados = None

    try:
        st.session_state.arquivo_entrada = arquivo

        system = get_planning_system(
            xlsx_file=arquivo,
            load_scenario=cenario_carga,
            load_xlsx_file=arquivo_carga,
        )

        st.session_state.system = system

        st.success(
            "Planilhas carregadas com sucesso."
        )

    except Exception as erro:
        st.session_state.system = None
        st.session_state.resultados = None
        st.error(
            "Não foi possível carregar as planilhas de entrada."
        )

        st.exception(erro)

else:
    st.session_state.system = None
    st.session_state.resultados = None
    st.info(
        "Carregue a planilha do sistema e a planilha de séries de carga "
        "para continuar."
    )


# ==========================================================
# RESUMO DO CENÁRIO
# ==========================================================
system = st.session_state.system

if system is not None:
    col1, col2, col3, col4 = st.columns(4)

    col1.metric(
        "Períodos",
        total_points,
    )

    col2.metric(
        "UTE",
        len(system.get("UTE", [])),
    )

    col3.metric(
        "UHE",
        len(system.get("UHE", [])),
    )

    col4.metric(
        "Barras",
        len(system.get("DBAR", [])),
    )

    with st.expander(
        "Ver resumo dos dados de entrada"
    ):
        st.write(
            "Carga disponível:",
            len(
                system["DGer"].get(
                    "Carga",
                    [],
                )
            ),
            "horas",
        )

        st.write(
            "Carga líquida disponível:",
            len(
                system["DGer"].get(
                    "Carga_liquida",
                    [],
                )
            ),
            "horas",
        )

    load_dist = system.get(
        "LOAD_DIST"
    )

    if (
        isinstance(load_dist, pd.DataFrame)
        and not load_dist.empty
    ):
        if "share" in load_dist.columns:
            shares = pd.to_numeric(
                load_dist["share"],
                errors="coerce",
            )

            soma_shares = float(
                shares.sum()
            )

            st.write(
                "Soma da distribuição de carga:",
                f"{soma_shares:.6f}",
            )

            st.write(
                "Quantidade de barras em LOAD_DIST:",
                len(load_dist),
            )

            if shares.isna().any():
                st.warning(
                    "Há valores não numéricos na coluna "
                    "'share' de LOAD_DIST."
                )

            elif abs(soma_shares - 1.0) <= 1e-6:
                st.success(
                    "A distribuição de carga soma 100%."
                )

            else:
                st.warning(
                    "A distribuição de carga não soma 100%."
                )

        else:
            st.warning(
                "A tabela LOAD_DIST não possui "
                "a coluna 'share'."
            )

    elif load_dist is None:
        st.warning(
            "A tabela LOAD_DIST não foi encontrada."
        )

    else:
        st.warning(
            "A tabela LOAD_DIST está vazia."
        )

#    # ids das utes
#    ute_ids_disponiveis = [
#        ute["id"]
#        for ute in system.get("UTE", [])
#    ]
#
#    selected_ids = st.sidebar.multiselect(
#        "UTE consideradas no modelo",
#        options=ute_ids_disponiveis,
#        default=[
#            ute_id
#            for ute_id in [
#                "geramar_ajuste_oil",
#                "coal_4",
#                "gas_1",
#                "gas_2",
#                "oil_4",
#            ]
#            if ute_id in ute_ids_disponiveis
#        ],
#    )




# ==========================================================
# SELEÇÃO DAS UTES
# ==========================================================
system = st.session_state.system

if system is not None:
    ute_ids_disponiveis = [
        ute["id"]
        for ute in system.get("UTE", [])
    ]

    selected_ids = st.sidebar.multiselect(
        "UTE consideradas no modelo",
        options=ute_ids_disponiveis,
        default=[
            ute_id
            for ute_id in 
            [
                "geramar_ajuste_oil",
                "coal_4",
                "gas_1",
                "gas_2",
               "oil_4",
            ]

            # ['geramar_ajuste_oil', 'p_itaqui_carvao', 'gas_2', 'oil_3', 'oil_4']
            if ute_id in ute_ids_disponiveis
        ],
        key="selected_utes",
    )

else:
    selected_ids = []

policy = st.sidebar.selectbox(
    "Política Operativa",
    ["free", "compact", "dispersed"],
    index=0
)

st.header("2. Executar otimização")

st.subheader("Configuração da rodada")

col_param1, col_param2, col_param3, col_param4 = (
    st.columns(4)
)

col_param1.metric(
    "Política",
    {
        "free": "Livre",
        "compact": "Compacta",
        "dispersed": "Dispersa",
    }.get(policy, policy),
)

col_param2.metric(
    "Máquinas da UHE",
    Nmaq,
)

col_param3.metric(
    "Pmin relativo",
    f"{pmin:.1f}",
)

col_param4.metric(
    "Fator α",
    f"{alpha:.1f}",
)

st.write(
    f"**UTE selecionadas:** {len(selected_ids)}"
)

#Nmaq = 5
#alpha = 0.5
#pmin = 0.3

if system is not None:
    system["UHE"][0].update({
        "Nmaq": Nmaq,
        "PmaxMaq": 1.5 * 99.89 * (0.69 / Nmaq),
        "PminMaq": (
            1.5
            * pmin
            * (99.89 * (0.69 / Nmaq))
        ),
        "QmaxMaq": 1.5 * 0.69 / Nmaq,
        "QminMaq": (
            1.5
            * (pmin * (99.89 * (0.69 / Nmaq)))
            / 99.89
        ),
        "TonUG": 1,
        "ToffUG": 1,
        "CHStart": 5,
        "PrevOnUG": [0] * Nmaq,
    })

    system["DGer"]["alpha_up"] = alpha
    system["DGer"]["alpha_down"] = alpha



executar = st.button(
    "Executar cenário",
    type="primary",
    use_container_width=True,
    disabled=system is None,
)

if executar:
    erros = validar_system(
        system=system,
        total_points=total_points,
    )

    if erros:
        st.error(
            "Foram encontrados problemas "
            "nos dados de entrada."
        )

        for erro in erros:
            st.write(f"• {erro}")

        st.stop()

    try:
        with st.spinner(
            "Executando o modelo de otimização..."
        ):
            (
                model,
                fob,
                df_final,
                status,
                indices_flex,
                cost_dict,
            ) = solve_lower_layer(
                system=system,
                selected_ids=selected_ids,
                policy=policy,
                total_points=total_points,
                scenario_name=nome_cenario,
                export_results=False,
            )

            if df_final is not None:

                resumo = {
                    "Nome_Cenario": nome_cenario,
                    "Cenario_Carga": cenario_carga,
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

                #df_resumo.to_csv(
                #    "ultima_execucao_resumo.csv",
                #    sep=";",
                #    decimal=",",
                #    encoding="utf-8-sig",
                #    index=False,
                #)
                arquivo_resumo = Path(
                    "./outputs/ultima_execucao_resumo.csv"
                )

                arquivo_resumo.parent.mkdir(
                    parents=True,
                    exist_ok=True,
                )

                df_resumo = df_resumo.copy()

                agora = datetime.now()

                df_resumo.insert(
                    0,
                    "id_execucao",
                    uuid4().hex[:8],
                )

                df_resumo.insert(
                    1,
                    "data_execucao",
                    agora.strftime("%d/%m/%Y"),
                )

                df_resumo.insert(
                    2,
                    "hora_execucao",
                    agora.strftime("%H:%M:%S"),
                )

                arquivo_ja_existe = arquivo_resumo.exists()

                df_resumo.to_csv(
                    arquivo_resumo,
                    mode="a",
                    header=not arquivo_ja_existe,
                    index=False,
                    sep=";",
                    decimal=",",
                    encoding="utf-8-sig",
                )

                df_final.to_csv(
                    "ultima_execucao_df_final.csv",
                    sep=";",
                    decimal=",",
                    encoding="utf-8-sig",
                    index=False,
                )

        st.session_state.resultados = {
            "model": model,
            "fob": fob,
            "df_final": df_final,
            "status": str(status),
            "indices_flex": indices_flex,
            "cost_dict": cost_dict,
            "selected_ids": selected_ids.copy(),
  

            # Parâmetros da rodada
            "Nmaq": Nmaq,
            "pmin": pmin,
            "alpha": alpha,
            "policy": policy,
            "nome_cenario": nome_cenario,
            "total_points": total_points,
        }
        config = {
            "timestamp": datetime.now().isoformat(),
            "policy": policy,
            "Nmaq": Nmaq,
            "pmin": pmin,
            "alpha": alpha,
            "selected_ids": selected_ids,
            "total_points": total_points,
        }
        with open("ultima_execucao_config.json", "w") as f:
            json.dump(config, f, indent=4)

    except Exception as erro:
        st.error(
            "Ocorreu um erro durante a execução."
        )

        st.exception(erro)

        with st.expander(
            "Detalhes técnicos"
        ):
            st.code(
                traceback.format_exc()
            )


# ==========================================================
# RESULTADOS
# ==========================================================
resultados = st.session_state.resultados

if resultados is not None:

    Nmaq_resultado = resultados.get(
        "Nmaq"
    )

    pmin_resultado = resultados.get(
        "pmin"
    )

    alpha_resultado = resultados.get(
        "alpha"
    )

    policy_resultado = resultados.get(
        "policy"
    )

    with st.expander(
        "Parâmetros utilizados nesta execução",
        expanded=True,
    ):
        col1, col2, col3, col4 = st.columns(4)

        col1.metric(
            "Nº de máquinas",
            Nmaq_resultado,
        )

        col2.metric(
            "Pmin relativo",
            f"{pmin_resultado:.1f}",
        )

        col3.metric(
            "Fator α",
            f"{alpha_resultado:.1f}",
        )

        col4.metric(
            "Política",
            policy_resultado,
        )
        
        st.header("3. Resultados")

        status = resultados["status"]

    if status == "optimal":
        st.success(
            "Solução ótima encontrada."
        )
    else:
        st.warning(
            f"O modelo terminou com status: {status}"
        )

    df_final = resultados["df_final"]
    indices_flex = (
        resultados["indices_flex"] or {}
    )
    cost_dict = (
        resultados["cost_dict"] or {}
    )

    resumo = calcular_resumo(
        df_final
    )

    #col1, col2, col3, col4 = st.columns(4)
    col1, col2, col3, col4 = st.columns([1, 1, 1, 1.5])


    fob = resultados["fob"]

    if fob is not None:
        col1.metric(
            "Função objetivo",
            f"{fob:,.2f}",
        )
    else:
        col1.metric(
            "Função objetivo",
            "N/D",
        )

    col2.metric(
        "Déficit total",
        f"{resumo['Deficit']:,.2f}",
    )

    col3.metric(
        "Corte total",
        f"{resumo['Curtailment']:,.2f}",
    )

    #lofpo_up = indices_flex.get(
    #    "LOFPO_up_mean",
    #    0.0,
    #)
#
    #col4.metric(
    #    "LOFPO subida",
    #    f"{lofpo_up:.2%}",
    #)

    with col4:

        st.markdown("**Flexibilidade**")

        c1, c2 = st.columns(2)

        with c1:
            st.caption("LOFPO ↑")
            st.write(f"{indices_flex.get('LOFPO_up_mean',0):.2%}")

            st.caption("IRRE ↑")
            st.write(f"{indices_flex.get('IRRE_up_rate',0):.2%}")

            st.caption("Horas ↑")
            st.write(f"{indices_flex.get('IRRE_up_hours',0):.1f} h")

        with c2:
            st.caption("LOFPO ↓")
            st.write(f"{indices_flex.get('LOFPO_down_mean',0):.2%}")

            st.caption("IRRE ↓")
            st.write(f"{indices_flex.get('IRRE_down_rate',0):.2%}")

            st.caption("Horas ↓")
            st.write(f"{indices_flex.get('IRRE_down_hours',0):.1f} h")

    tab1, tab2, tab3, tab4 = st.tabs([
        "Balanço",
        "Operação",
        "Flexibilidade",
        "Custos",
    ])

    with tab1:
        try:
            selected_ids_resultado = resultados.get(
                "selected_ids",
                []
            )

            system_grafico = deepcopy(system)

            #system_grafico["config"]["load_scenario"] = (
            #    cenario_carga
            #)

            system_grafico["UTE"] = [
                ute
                for ute in system.get("UTE", [])
                if ute["id"] in selected_ids_resultado
            ]

            figura = plot_balanco_energia(
                op_system=system_grafico,
                df_final=df_final,
                n_uhe=len(
                    system_grafico.get("UHE", [])
                ),
                n_ute=len(
                    system_grafico.get("UTE", [])
                ),
            )

            st.plotly_chart(
                figura,
                use_container_width=True,
            )

        except Exception as erro:
            st.warning(
                "Não foi possível gerar "
                "o gráfico de balanço."
            )

            st.exception(erro)
    
    with tab2:
        st.dataframe(
            df_final,
            use_container_width=True,
        )

        csv_operacao = df_final.to_csv(
            index=False,
            sep=";",
            decimal=",",
        ).encode("utf-8-sig")

        st.download_button(
            "Baixar operação em CSV",
            data=csv_operacao,
            file_name=(
                f"{nome_cenario}_operacao.csv"
            ),
            mime="text/csv",
        )

    with tab3:
        if indices_flex:
            indicadores = {
                chave: valor
                for chave, valor
                in indices_flex.items()
                if chave != "df_detail"
            }

            st.json(
                indicadores
            )

            detalhe = indices_flex.get(
                "df_detail"
            )

            if detalhe is not None:
                st.dataframe(
                    detalhe,
                    use_container_width=True,
                )

                csv_flex = detalhe.to_csv(
                    index=True,
                    sep=";",
                    decimal=",",
                ).encode("utf-8-sig")

                st.download_button(
                    "Baixar detalhamento "
                    "de flexibilidade",
                    data=csv_flex,
                    file_name=(
                        f"{nome_cenario}"
                        "_flexibilidade.csv"
                    ),
                    mime="text/csv",
                )
        else:
            st.info(
                "Não há indicadores de "
                "flexibilidade disponíveis."
            )

    with tab4:
        if cost_dict:
            df_custos = pd.DataFrame(
                list(cost_dict.items()),
                columns=[
                    "Componente",
                    "Valor",
                ],
            )

            st.dataframe(
                df_custos,
                use_container_width=True,
            )

            st.bar_chart(
                df_custos.set_index(
                    "Componente"
                )
            )
        else:
            st.info(
                "Não há detalhamento de custos."
            )