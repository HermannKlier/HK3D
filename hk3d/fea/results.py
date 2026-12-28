# -*- coding: utf-8 -*-
"""Post-proceso de resultados (S4 de M5): envuelve `hk3d/frd.py`."""

import numpy as np

from .. import frd as _frd


def max_results(frd_path):
    """Máximos del último step: `u_max_mm`, `mises_max_mpa`, `n_nodos`."""
    res = _frd.resultados_maximos(str(frd_path))
    return {
        "u_max_mm": float(res["u_max_mm"]),
        "mises_max_mpa": float(res["mises_max_mpa"]),
        "n_nodos": int(res["n_nodos"]),
    }


def nodal_mises(frd_path):
    """Von Mises nodal de todos los nodos del último step (lista de floats)."""
    bloques = _frd.leer_bloques(str(frd_path))
    stress = bloques.get("STRESS", {})
    salida = []
    for componentes in stress.values():
        sxx, syy, szz, sxy, syz, szx = componentes[:6]
        salida.append(
            (0.5 * ((sxx - syy) ** 2 + (syy - szz) ** 2 + (szz - sxx) ** 2)
             + 3.0 * (sxy ** 2 + syz ** 2 + szx ** 2)) ** 0.5
        )
    return salida


def mises_percentil(frd_path, pct=99.9):
    """Percentil `pct` del von Mises nodal: métrica robusta para independencia.

    El máximo nodal de una pieza empotrada cae en la singularidad del borde
    del empotramiento y crece con el refinamiento (no converge); el percentil
    alto sí converge.
    """
    valores = nodal_mises(frd_path)
    if not valores:
        return 0.0
    return float(np.percentile(np.asarray(valores, dtype=float), pct))


def factor_seguridad(mises_max_mpa, fy_mpa):
    """SF = fy / von Mises máximo (infinito si la tensión es nula)."""
    mises_max_mpa = float(mises_max_mpa)
    if mises_max_mpa <= 0.0:
        return float("inf")
    return float(fy_mpa) / mises_max_mpa
