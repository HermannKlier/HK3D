# -*- coding: utf-8 -*-
"""Detección de interferencias entre componentes (S3 de M8).

Interseca por pares los sólidos (operación `common` del kernel) y reporta
solo los solapes con volumen mayor que el umbral: dos componentes que se
tocan en una cara (volumen común 0) no son interferencia. Un componente con
geometría inválida lanza `KernelError` (nunca se reporta "libre").
"""

from ..kernel.occ import OccBackend

#: Volumen común (mm³) por encima del cual hay interferencia.
UMBRAL_MM3 = 1e-6


def check(assembly, kernel=None, threshold=UMBRAL_MM3):
    """Interferencias por pares: `{interferences, volume_mm3, pairs}`."""
    kernel = kernel or OccBackend()
    identificadores = list(assembly.components)
    formas = {}
    for componente in identificadores:
        formas[componente] = assembly.shape_of(componente, kernel)

    interferencias = []
    pares = 0
    for indice, a in enumerate(identificadores):
        for b in identificadores[indice + 1:]:
            pares += 1
            comun = kernel.boolean("common", formas[a], formas[b])
            volumen = float(kernel.volume(comun))
            if volumen > float(threshold):
                interferencias.append({"a": a, "b": b, "volume_mm3": volumen})

    total = sum(item["volume_mm3"] for item in interferencias)
    return {
        "interferences": interferencias,
        "volume_mm3": total,
        "pairs": pares,
        "max_volume_mm3": max((i["volume_mm3"] for i in interferencias), default=0.0),
    }
