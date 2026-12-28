# -*- coding: utf-8 -*-
"""Feature `revolve` (S3): revoluciona un perfil `(r, z)` alrededor de un eje.

Parámetros (evaluados por el núcleo, aceptan expresiones):
- `angle_deg` (alias `angle`): ángulo de revolución en grados (por defecto 360);
- `axis_origin` (opcional): punto del eje `[x, y, z]` (por defecto el origen);
- `axis_direction` (opcional): dirección del eje `[x, y, z]` (por defecto +Z);
- `profile` (opcional): perfil explícito como lista de puntos `(r, z)`.

Si no se pasa `profile`, se usa la forma de la primera `Ref` de entrada (la
lista de puntos del croquis, interpretada como `(r, z)`).

Depende de: hk3d/features/base.py y el kernel inyectado en `ApplyContext`.
"""

from ..core.model import Result
from .base import FeatureImpl, number_param, profile_input, vector_param

__all__ = ["RevolveImpl", "REVOLVE_IMPL"]


class RevolveImpl(FeatureImpl):
    """Revolución de un perfil `(r, z)` alrededor de un eje."""

    type = "revolve"

    def compute(self, ctx):
        profile = profile_input(ctx)
        angle_deg = number_param(ctx, ("angle_deg", "angle"), default=360.0)
        axis_origin = vector_param(ctx, "axis_origin", default=(0.0, 0.0, 0.0))
        axis_direction = vector_param(ctx, "axis_direction", default=(0.0, 0.0, 1.0))
        shape = ctx.kernel.revolve_profile(profile, angle_deg, axis_origin, axis_direction)
        return Result(
            shape=shape,
            feature_id=ctx.feature.id,
            type=self.type,
            meta={
                "angle_deg": angle_deg,
                "axis_origin": axis_origin,
                "axis_direction": axis_direction,
            },
        )


REVOLVE_IMPL = RevolveImpl()
