# -*- coding: utf-8 -*-
"""Feature `extrude` (S3): extruye un perfil 2D una distancia `depth`.

Parámetros (evaluados por el núcleo, aceptan expresiones como `"L/2"`):
- `depth` (alias `distance`, `length`): distancia de extrusión en mm;
- `direction` (opcional): vector `[x, y, z]` de extrusión (por defecto +Z);
- `profile` (opcional): perfil explícito como lista de puntos `(x, y)`.

Si no se pasa `profile`, el perfil es la forma de la primera `Ref` de entrada:
el `Result` de la feature de croquis es la lista de puntos del contorno
exterior cerrado (`hk3d/sketch/feature.py`).

Depende de: hk3d/features/base.py y el kernel inyectado en `ApplyContext`.
"""

from ..core.model import Result
from .base import FeatureImpl, number_param, profile_input, vector_param

__all__ = ["ExtrudeImpl", "EXTRUDE_IMPL"]


class ExtrudeImpl(FeatureImpl):
    """Extrusión de un perfil 2D (croquis o cara) según `depth`."""

    type = "extrude"

    def compute(self, ctx):
        profile = profile_input(ctx)
        depth = number_param(ctx, ("depth", "distance", "length"))
        direction = ctx.params.get("direction")
        if direction is not None:
            direction = vector_param(ctx, "direction")
        elif profile is not None and not isinstance(profile, (list, tuple)):
            # Perfil ya en 3D (cara de un croquis en plano XZ/YZ): extruir por su normal.
            from ..kernel import shapes as _shapes

            normal = _shapes.face_normal(profile)
            if normal is not None:
                direction = normal
        shape = ctx.kernel.extrude_profile(profile, depth, direction)
        return Result(
            shape=shape,
            feature_id=ctx.feature.id,
            type=self.type,
            meta={"depth": depth, "direction": direction},
        )


EXTRUDE_IMPL = ExtrudeImpl()
