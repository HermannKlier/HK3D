# -*- coding: utf-8 -*-
"""Optimización `parámetros → solve → scipy` (S4 de M7).

`optimize(doc, study, objective, constraints, bounds, max_iter)` minimiza una
métrica (por defecto el volumen) moviendo parámetros del documento, y en cada
evaluación actualiza parámetros, recomputa, malla y corre el estudio FEA.

- `bounds`: `{nombre_de_parametro: (min, max)}`.
- `constraints`: `{metrica: cota_maxima}` (p. ej. `{"mises_max_mpa": 200.0}`).
- El presupuesto de solves es duro: nunca se corren más de `max_iter`.
- Un recompute que falla dentro del loop se propaga como `KernelError`
  nombrando la iteración culpable.
"""

from scipy.optimize import minimize

from ..core.errors import KernelError
from ..core.graph import recompute
from ..kernel.occ import OccBackend

#: Penalización relativa por violar una restricción (multiplica al objetivo).
PENALIZACION = 1.0e3


class _PresupuestoAgotado(Exception):
    """Se terminó el presupuesto de solves (`max_iter`)."""


def _volumen(report, kernel):
    total = 0.0
    for resultado in report.values():
        shape = resultado.shape
        if shape is None or isinstance(shape, (list, tuple, dict)):
            continue
        total += float(kernel.volume(shape))
    return total


def optimize(doc, study, objective="volume", constraints=None, bounds=None,
             max_iter=6, kernel=None):
    """Minimiza `objective` respetando `constraints` dentro de `bounds`."""
    kernel = kernel or getattr(study, "kernel", None) or OccBackend()
    study.kernel = kernel
    study.doc = doc
    constraints = dict(constraints or {})
    bounds = dict(bounds or {})
    nombres = sorted(bounds)
    if not nombres:
        raise ValueError("bounds vacío: no hay parámetros que optimizar")
    if objective != "volume" and not callable(objective):
        raise ValueError("objective debe ser 'volume' o un callable")

    originales = dict(doc.parameters)
    inicial = [float(doc.parameters.get(nombre, sum(bounds[nombre]) / 2.0))
               for nombre in nombres]
    historial = []

    def evaluar(x):
        if len(historial) >= int(max_iter):
            raise _PresupuestoAgotado()
        valores = {nombre: float(valor) for nombre, valor in zip(nombres, x)}
        doc.parameters.update(valores)
        try:
            report = recompute(doc, kernel)
        except KernelError as exc:
            raise KernelError(
                exc.operation,
                "iteración %d: %s" % (len(historial) + 1, exc.diagnosis),
            )
        volumen = _volumen(report, kernel)
        resultado = study.run()
        violacion = 0.0
        for metrica, cota in constraints.items():
            valor = float(resultado[metrica])
            if valor > float(cota):
                violacion = max(violacion, (valor - float(cota)) / abs(float(cota)))
        registro = {
            "iteration": len(historial) + 1,
            "params": valores,
            "volume": volumen,
            "u_max_mm": float(resultado["u_max_mm"]),
            "mises_max_mpa": float(resultado["mises_max_mpa"]),
            "feasible": violacion <= 0.0,
            "constraint_violation": violacion,
        }
        historial.append(registro)
        valor_objetivo = volumen if objective == "volume" else float(objective(resultado))
        return valor_objetivo * (1.0 + PENALIZACION * violacion)

    try:
        minimize(
            evaluar,
            inicial,
            method="Nelder-Mead",
            bounds=[(float(bounds[n][0]), float(bounds[n][1])) for n in nombres],
            options={"maxiter": int(max_iter), "xatol": 1e-2, "fatol": 1e-1},
        )
    except _PresupuestoAgotado:
        pass

    factibles = [registro for registro in historial if registro["feasible"]]
    candidatos = factibles or historial
    mejor = min(candidatos, key=lambda registro: registro["volume"])
    doc.parameters.clear()
    doc.parameters.update(originales)
    doc.parameters.update(mejor["params"])
    return {
        "params": dict(mejor["params"]),
        "volume": mejor["volume"],
        "u_max_mm": mejor["u_max_mm"],
        "mises_max_mpa": mejor["mises_max_mpa"],
        "feasible": bool(factibles),
        "history": historial,
        "iterations": len(historial),
        "solves": len(historial),
    }
