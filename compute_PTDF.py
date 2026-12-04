
import numpy as np

def compute_PTDF(lines, nb, slack):
    """
    lines = lista de (de, para, x)
    nb    = número de barras
    slack = índice da barra de referência
    """

    nl = len(lines)

    # ---------------------------
    # 1. Matriz de incidência A
    # ---------------------------
    A = np.zeros((nl, nb))

    for ell, (i, j, x) in enumerate(lines):
        A[ell, i] =  1
        A[ell, j] = -1

    # ---------------------------
    # 2. Matriz X = diag(1/x_l)
    # ---------------------------
    Xinv = np.diag([1.0/line[2] for line in lines])

    # ---------------------------
    # 3. Matriz B = A^T * Xinv * A
    # ---------------------------
    B = A.T @ Xinv @ A

    # ---------------------------
    # 4. Remover a linha e coluna do slack (B reduzida)
    # ---------------------------
    keep = [b for b in range(nb) if b != slack]
    B_reduced = B[np.ix_(keep, keep)]

    # ---------------------------
    # 5. Inversão da B reduzida
    # ---------------------------
    B_inv = np.linalg.inv(B_reduced)

    # ---------------------------
    # 6. Montar matriz "extended" da B_inv
    # para recolocar o slack como zero
    # ---------------------------
    B_full = np.zeros((nb, nb))
    for a, i in enumerate(keep):
        for b, j in enumerate(keep):
            B_full[i, j] = B_inv[a, b]

    # ---------------------------
    # 7. Calcular PTDF = Xinv * A * B_full
    # ---------------------------
    PTDF = Xinv @ A @ B_full

    return PTDF
