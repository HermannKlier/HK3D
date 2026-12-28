# -*- coding: utf-8 -*-
"""Feature `mirror` (S3): refleja el cuerpo aguas arriba respecto de un plano.

Parámetros:
- `plane_origin` (opcional): punto del plano `[x, y, z]` (por defecto el origen);
- `plane_normal` (opcional): normal del plano `[x, y, z]` (por defecto +X);
- `mirror` (opcional): dict con banderas anidadas, `{"merge": false}` para
  devolver sólo la copia reflejada (por defecto se fusiona con el cuerpo, que es
  lo que hace un espejo de cuerpo en CAD).

Depende de: hk3d/features/base.py y el kernel inyectado en `ApplyContext`.
"""

from ..core.model import Result
from .base import FeatureImpl, body_shape, flag_option, vector_param

__all__ = ["MirrorImpl", "MIRROR_IMPL"]


class MirrorImpl(FeatureImpl):
    """Espejo de un cuerpo respecto de un plano (con fusión opcional)."""

    type = "mirror"

    def compute(self, ctx):
        body = body_shape(ctx)
        plane_origin = vector_param(ctx, "plane_origin", default=(0.0, 0.0, 0.0))
        plane_normal = vector_param(ctx, "plane_normal", default=(1.0, 0.0, 0.0))
        merge = flag_option(ctx, ("mirror",), default=True, key="merge")
        mirrored = ctx.kernel.mirror(body, plane_origin, plane_normal)
        # El kernel devuelve sólo la copia reflejada (no fusiona): la fusión con
        # el cuerpo original es parte de la feature.
        shape = ctx.kernel.boolean("fuse", body, mirrored) if merge else mirrored
        return Result(
            shape=shape,
            feature_id=ctx.feature.id,
            type=self.type,
            meta={
                "plane_origin": plane_origin,
                "plane_normal": plane_normal,
                "merge": merge,
            },
        )


MIRROR_IMPL = MirrorImpl()
