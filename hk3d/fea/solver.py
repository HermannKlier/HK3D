# -*- coding: utf-8 -*-
"""Solve con CalculiX `ccx` por subproceso (S4 de M5).

Reutiliza `hk3d/pipeline.py::resolver` (que corre `paths.CCX` como proceso
aparte) y `hk3d/fea/results.py` (que envuelve el parser `.frd` de M1): acá
no se reimplementa ni el parser ni el solver.
"""

import time

from .. import pipeline
from . import results


class SolverError(Exception):
    """`ccx` terminó con código ≠ 0 o no dejó resultados."""


def solve(inp_path, material="A36", fy=None, timeout=600):
    """Corre `ccx` sobre `inp_path` y devuelve el resultado con SF y tiempo.

    Claves: `u_max_mm`, `mises_max_mpa`, `n_nodos`, `sf`, `wall_time_s`,
    `frd`, `material`.
    """
    if material not in pipeline.MATERIALES:
        raise SolverError("material desconocido: %r" % (material,))
    fy_mpa = float(fy if fy is not None else pipeline.MATERIALES[material]["fy"])
    inicio = time.perf_counter()
    try:
        job, frd_path, dat_path = pipeline.resolver(inp_path, timeout=timeout)
    except RuntimeError as exc:  # pipeline.resolver lanza RuntimeError si ccx falla
        raise SolverError(str(exc))
    except FileNotFoundError as exc:
        raise SolverError("no se encontró el binario de CalculiX: %s" % (exc,))
    res = results.max_results(frd_path)
    res.update(
        {
            "mises_p999_mpa": results.mises_percentil(frd_path),
            "sf": results.factor_seguridad(res["mises_max_mpa"], fy_mpa),
            "fy_mpa": fy_mpa,
            "material": material,
            "wall_time_s": time.perf_counter() - inicio,
            "frd": str(frd_path),
            "dat": str(dat_path),
            "job": job,
        }
    )
    return res
