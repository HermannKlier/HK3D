# -*- coding: utf-8 -*-
"""Feature `chamfer` (S3/S4): chaflana aristas del cuerpo aguas arriba.

Parámetros:
- `distance` (alias `d`): distancia del chaflán en mm.

Entradas: la forma base es la de la feature de la primera `Ref` (ver
`base.body_shape`); las `Ref` de `kind="edge"` seleccionan las aristas a
chaflanar y se resuelven por `TopoId` (S4). Sin `Ref` de arista se chaflanan
todas las aristas (comportamiento del kernel).

Depende de: hk3d/features/base.py y el kernel inyectado en `ApplyContext`.
"""

from ..core.model import Result
from .base import FeatureImpl, body_shape, number_param, selector_shapes

__all__ = ["ChamferImpl", "CHAMFER_IMPL"]


class ChamferImpl(FeatureImpl):
    """Chaflán de aristas con distancia constante."""

    type = "chamfer"

    def compute(self, ctx):
        body = body_shape(ctx)
        edges = selector_shapes(ctx, ("edge",))
        distance = number_param(ctx, ("distance", "d"))
        shape = ctx.kernel.chamfer(body, edges, distance)
        return Result(
            shape=shape,
            feature_id=ctx.feature.id,
            type=self.type,
            meta={"distance": distance, "edges": None if edges is None else len(edges)},
        )


CHAMFER_IMPL = ChamferImpl()
