# -*- coding: utf-8 -*-
"""Feature `fillet` (S3/S4): redondea aristas del cuerpo aguas arriba.

Parámetros:
- `radius` (alias `r`): radio de redondeo en mm.

Entradas: la forma base es la de la feature de la primera `Ref` (ver
`base.body_shape`); las `Ref` de `kind="edge"` seleccionan las aristas a
redondear y se resuelven por `TopoId` (S4). Sin `Ref` de arista se redondean
todas las aristas (comportamiento del kernel).

Depende de: hk3d/features/base.py y el kernel inyectado en `ApplyContext`.
"""

from ..core.model import Result
from .base import FeatureImpl, body_shape, number_param, selector_shapes

__all__ = ["FilletImpl", "FILLET_IMPL"]


class FilletImpl(FeatureImpl):
    """Redondeo de aristas con radio constante."""

    type = "fillet"

    def compute(self, ctx):
        body = body_shape(ctx)
        edges = selector_shapes(ctx, ("edge",))
        radius = number_param(ctx, ("radius", "r"))
        shape = ctx.kernel.fillet(body, edges, radius)
        return Result(
            shape=shape,
            feature_id=ctx.feature.id,
            type=self.type,
            meta={"radius": radius, "edges": None if edges is None else len(edges)},
        )


FILLET_IMPL = FilletImpl()
