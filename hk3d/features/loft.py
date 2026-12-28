# -*- coding: utf-8 -*-
"""Feature `loft` (M11): sólido por secciones (loft) a través de 2+ croquis.

Entradas: dos o más `Ref` a croquis (o perfiles) en distintos planos/alturas.
Parámetros: `solid` (por defecto True), `ruled` (por defecto False).
"""

from ..core.model import Result
from .base import FeatureImpl, flag_option

__all__ = ["LoftImpl", "LOFT_IMPL"]


class LoftImpl(FeatureImpl):
    """Loft entre secciones."""

    type = "loft"

    def compute(self, ctx):
        # Secciones en el orden de `ctx.refs`: sirven listas de puntos (croquis
        # en XY) o caras (croquis en otro plano), por eso no se filtra por
        # `geometry_inputs`.
        secciones = []
        for ref in ctx.refs:
            forma = ctx.input_shapes.get(getattr(ref, "feature_id", None))
            if forma is not None:
                secciones.append(forma)
        if len(secciones) < 2:
            return Result(
                shape=None,
                feature_id=ctx.feature.id,
                type=self.type,
                meta={"sections": len(secciones), "error": "hacen falta 2 secciones"},
            )
        solido = flag_option(ctx, ("solid",), default=True)
        reglado = flag_option(ctx, ("ruled",), default=False)
        forma = ctx.kernel.loft(secciones, is_solid=solido, ruled=reglado)
        return Result(
            shape=forma,
            feature_id=ctx.feature.id,
            type=self.type,
            meta={"sections": len(secciones), "solid": bool(solido), "ruled": bool(reglado)},
        )


LOFT_IMPL = LoftImpl()
