# -*- coding: utf-8 -*-
"""Feature `pattern` (S3): repite una forma y fusiona las copias (matriz).

Parámetros:
- `count` (alias `copies`): cantidad de copias (incluye la original);
- `spacing` (alias `step`): paso de la matriz lineal en mm;
- `direction` (opcional): dirección de la matriz lineal `[x, y, z]` (+X);
- `axis_origin`, `axis_direction` (opcionales): eje de la matriz circular;
- `step_angle_deg` (alias `step_angle`, `angle_deg`): paso angular (grados);
- `pattern` (opcional): dict con el tipo de matriz, porque el núcleo evalúa los
  string de primer nivel como expresión numérica:
  `{"kind": "linear"}` | `{"kind": "circular"}` (por defecto `linear`).

La forma que se repite es el cuerpo de entrada (`base.body_shape`): p. ej. la
herramienta cilíndrica de un agujero, que luego se corta con un `boolean`.

Depende de: hk3d/features/base.py y el kernel inyectado en `ApplyContext`.
"""

from ..core.model import Result
from .base import FeatureImpl, body_shape, number_param, text_option, vector_param

__all__ = ["PatternImpl", "PATTERN_IMPL", "PATTERN_KINDS"]

#: Tipos de matriz soportados (lista cerrada del kernel).
PATTERN_KINDS = ("linear", "circular")


class PatternImpl(FeatureImpl):
    """Matriz lineal o circular de un cuerpo, con fusión de las copias."""

    type = "pattern"

    def compute(self, ctx):
        body = body_shape(ctx)
        kind = text_option(ctx, ("pattern", "matrix"), default="linear", choices=PATTERN_KINDS)
        count = int(round(number_param(ctx, ("count", "copies"), default=2.0)))
        spacing = number_param(ctx, ("spacing", "step"), default=0.0)
        direction = vector_param(ctx, "direction", default=(1.0, 0.0, 0.0))
        axis_origin = vector_param(ctx, "axis_origin", default=(0.0, 0.0, 0.0))
        axis_direction = vector_param(ctx, "axis_direction", default=(0.0, 0.0, 1.0))
        step_angle_deg = number_param(
            ctx, ("step_angle_deg", "step_angle", "angle_deg"), default=0.0
        )
        shape = ctx.kernel.pattern(
            body,
            kind,
            count,
            spacing=spacing,
            direction=direction,
            axis_origin=axis_origin,
            axis_direction=axis_direction,
            step_angle_deg=step_angle_deg,
        )
        return Result(
            shape=shape,
            feature_id=ctx.feature.id,
            type=self.type,
            meta={
                "kind": kind,
                "count": count,
                "spacing": spacing,
                "direction": direction,
                "step_angle_deg": step_angle_deg,
            },
        )


PATTERN_IMPL = PatternImpl()
