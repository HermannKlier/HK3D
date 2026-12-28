# -*- coding: utf-8 -*-
"""Feature `sweep` (M11): barre un perfil por un camino.

Entrada: `Ref` al croquis del perfil (perfil cerrado).
Parámetros: `path` = lista de puntos `[[x, y, z], ...]` del recorrido.
"""

from ..core.model import Result
from .base import FeatureImpl, profile_input

__all__ = ["SweepImpl", "SWEEP_IMPL"]


class SweepImpl(FeatureImpl):
    """Barrido de un perfil por un camino 3D."""

    type = "sweep"

    def compute(self, ctx):
        perfil = profile_input(ctx)
        camino = ctx.params.get("path") or []
        if perfil is None or len(camino) < 2:
            return Result(
                shape=None,
                feature_id=ctx.feature.id,
                type=self.type,
                meta={"error": "falta perfil o camino"},
            )
        forma = ctx.kernel.sweep(perfil, camino)
        return Result(
            shape=forma,
            feature_id=ctx.feature.id,
            type=self.type,
            meta={"path_points": len(camino)},
        )


SWEEP_IMPL = SweepImpl()
