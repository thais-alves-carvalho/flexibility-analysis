from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR
RESULTS_DIR = PROJECT_DIR / "Resultados"

DEFAULT_LOFPO_TARGET = 0.10
DEFAULT_MAX_ITER = 10
DEFAULT_POLICY = "free"
DEFAULT_HISTORY_FILENAME = "history.csv"
DEFAULT_LOWER_LAYER_SUMMARY_FILENAME = "teste_lower_layer_resumo.csv"

DEFAULT_FLEX_MULTIPLIER = 1.0
DEFAULT_ALPHA_UP = 0
DEFAULT_ALPHA_DOWN = 0
DEFAULT_CFLEX = 1e3

DEFAULT_TIME_STEP_HOURS = 1.0
DEFAULT_BURN_IN_HOURS = 6

CSV_SEPARATOR = ";"
CSV_DECIMAL = ","
CSV_ENCODING = "utf-8-sig"

PLOT_DPI = 200
PLOT_FIGSIZE = (18, 4.2)
PLOT_COLORS = {
    "hydro": "#9ecae1",
    "thermal": "#6b6b6b",
}

DEFAULT_NMAQ = 5
DEFAULT_PMIN = 0.4
DEFAULT_PLOT_FILES = {
    "alpha=0.7": "free_N5_Alpha0.7_Pmin0.3_operacao.csv",
    "alpha=0.5": "free_N5_Alpha0.5_Pmin0.3_operacao.csv",
    "alpha=0.3": "free_N5_Alpha0.3_Pmin0.3_operacao.csv",
}

DEFAULT_PMAX_UTE = [90.0, 50.0, 100.0, 12.0, 12.0]
DEFAULT_PMIN_UTE = [30.0, 25.0, 25.0, 2.0, 5.0]

DEFAULT_HYDRO_QMAX = 1.5
DEFAULT_HYDRO_PROD = 99.89
DEFAULT_HYDRO_FACTOR = 0.69

DEFAULT_PLOT_BASENAME = "reserva_empilhada_hydro_thermal"